from __future__ import annotations

import asyncio
import json
import math
import os
import re
import shutil
import threading
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from typing import Callable, Literal
from uuid import uuid4

from ..schemas import JobStatus, SolverJobResponse, SolverStatus
from .project_manager import ProjectConfigurationError, ProjectNotFoundError

OPENFOAM_BASHRC = Path(
    os.environ.get("OPENFOAM_BASHRC", "/opt/openfoam14/etc/bashrc")
)
TERMINAL_JOB_STATUSES = {JobStatus.COMPLETED, JobStatus.FAILED}
EventKind = Literal["log", "status", "reset", "metrics"]
TIME_PATTERN = re.compile(r"^Time = ([0-9eE.+-]+)s?")
COURANT_PATTERN = re.compile(
    r"Courant Number mean: ([0-9eE.+-]+) max: ([0-9eE.+-]+)"
)
RESIDUAL_PATTERN = re.compile(
    r"Solving for (Ux|Uy|Uz|p|p_rgh|k|omega|e|h), Initial residual = ([0-9eE.+-]+)"
)
NUMERIC_DIRECTORY_PATTERN = re.compile(r"^(?:\d+(?:\.\d*)?|\.\d+)$")


class SolverLogParser:
    def __init__(self) -> None:
        self.current_time: float | None = None
        self.residuals: dict[str, float] = {}
        self.courant_mean: float | None = None
        self.courant_max: float | None = None

    def feed(self, line: str) -> dict[str, object] | None:
        completed: dict[str, object] | None = None
        time_match = TIME_PATTERN.match(line)
        if time_match:
            completed = self.flush()
            parsed_time = float(time_match.group(1))
            self.current_time = parsed_time if math.isfinite(parsed_time) else None
            return completed

        courant_match = COURANT_PATTERN.search(line)
        if courant_match:
            mean, maximum = map(float, courant_match.groups())
            if math.isfinite(mean) and math.isfinite(maximum):
                self.courant_mean = mean
                self.courant_max = maximum

        residual_match = RESIDUAL_PATTERN.search(line)
        if residual_match:
            field_name, value = residual_match.groups()
            residual = float(value)
            if math.isfinite(residual):
                self.residuals[field_name] = residual
        return completed

    def flush(self) -> dict[str, object] | None:
        if self.current_time is None or not (
            self.residuals or self.courant_mean is not None
        ):
            self.residuals = {}
            self.courant_mean = None
            self.courant_max = None
            return None

        result: dict[str, object] = {
            "time": self.current_time,
            "residuals": self.residuals.copy(),
        }
        if self.courant_mean is not None:
            result["courantMean"] = self.courant_mean
        if self.courant_max is not None:
            result["courantMax"] = self.courant_max
        self.residuals = {}
        self.courant_mean = None
        self.courant_max = None
        return result


@dataclass(frozen=True)
class SolverEvent:
    event_id: int
    kind: EventKind
    data: dict[str, object]


@dataclass
class SolverJob:
    job_id: str
    project_id: str
    status: JobStatus
    started_at: datetime
    events: list[SolverEvent] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    return_code: int | None = None
    finished_at: datetime | None = None
    task: asyncio.Task[None] | None = None
    process: asyncio.subprocess.Process | None = None
    next_event_id: int = 1
    started_monotonic: float = field(default_factory=monotonic)


class SolverRunner:
    def __init__(
        self,
        on_status_change: Callable[[str, SolverStatus], None],
    ) -> None:
        self._on_status_change = on_status_change
        self._jobs: dict[str, SolverJob] = {}
        self._lock = threading.RLock()

    @staticmethod
    def available_cpu_cores() -> int:
        return os.cpu_count() or 1

    def has_active_job(self, project_id: str) -> bool:
        with self._lock:
            return any(
                job.project_id == project_id and job.status not in TERMINAL_JOB_STATUSES
                for job in self._jobs.values()
            )

    def create_job(
        self,
        project_id: str,
        case_dir: Path,
        has_mesh: bool,
        solver_name: Literal["incompressibleFluid", "fluid"] = "incompressibleFluid",
        target_end_time: float = 100.0,
    ) -> SolverJob:
        with self._lock:
            if self.has_active_job(project_id):
                raise RuntimeError(
                    f"Project '{project_id}' already has an active solver job."
                )
            if not OPENFOAM_BASHRC.is_file():
                raise FileNotFoundError(
                    f"OpenFOAM environment not found: {OPENFOAM_BASHRC}"
                )
            self._clean_previous_outputs(case_dir)

            job = SolverJob(
                job_id=uuid4().hex,
                project_id=project_id,
                status=JobStatus.QUEUED,
                started_at=datetime.now(timezone.utc),
            )
            self._jobs[job.job_id] = job
            self._emit(job, "status", {"status": JobStatus.QUEUED.value})
            job.task = asyncio.create_task(
                self._execute(
                    job,
                    case_dir,
                    has_mesh,
                    solver_name,
                    target_end_time,
                )
            )
            return job

    def get_job(self, job_id: str) -> SolverJob:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(f"Solver job '{job_id}' was not found.")
        return job

    def to_response(self, job: SolverJob, events_url: str) -> SolverJobResponse:
        return SolverJobResponse(
            jobId=job.job_id,
            projectId=job.project_id,
            status=job.status,
            startedAt=job.started_at,
            returnCode=job.return_code,
            eventsUrl=events_url,
        )

    async def stream_events(
        self,
        job_id: str,
        last_event_id: int = 0,
    ) -> AsyncIterator[str]:
        job = self.get_job(job_id)
        cursor = max(last_event_id, 0)
        while True:
            job.changed.clear()
            while cursor < len(job.events):
                event = job.events[cursor]
                cursor = event.event_id
                yield self._sse(event.event_id, event.kind, event.data)

            if job.status in TERMINAL_JOB_STATUSES and cursor >= job.next_event_id - 1:
                return

            try:
                await asyncio.wait_for(job.changed.wait(), timeout=15)
            except TimeoutError:
                yield ": keep-alive\n\n"

    async def _execute(
        self,
        job: SolverJob,
        case_dir: Path,
        has_mesh: bool,
        solver_name: Literal["incompressibleFluid", "fluid"],
        target_end_time: float,
    ) -> None:
        script = r"""
source "$1" || { printf '[openflow] Failed to source OpenFOAM environment: %s\n' "$1" >&2; exit 1; }
export HWLOC_COMPONENTS=-gl
cd "$2" || { printf '[openflow] Case directory not found: %s\n' "$2" >&2; exit 1; }

run_step()
{
    printf '\n[openflow] Running:'
    printf ' %s' "$@"
    printf '\n'
    "$@"
    result=$?
    if [ "$result" -ne 0 ]; then
        printf '[openflow] Command failed with exit code %s\n' "$result" >&2
    fi
    return "$result"
}

run_step blockMesh || exit $?
if [ "$4" = "1" ]; then
    run_step surfaceFeatures || exit $?
    run_step snappyHexMesh || exit $?
fi
if [ "$3" -gt 1 ]; then
    run_step decomposePar -force || exit $?
    run_step mpirun --use-hwthread-cpus --oversubscribe -np "$3" foamRun -solver "$5" -parallel || exit $?
    run_step reconstructPar || exit $?
else
    run_step foamRun -solver "$5" || exit $?
fi
"""
        self._set_status(job, JobStatus.RUNNING)
        environment = os.environ.copy()
        environment["HWLOC_COMPONENTS"] = "-gl"
        parser = SolverLogParser()

        try:
            job.process = await asyncio.create_subprocess_exec(
                "bash",
                "-lc",
                script,
                "openflow-solver",
                str(OPENFOAM_BASHRC),
                str(case_dir),
                str(self.available_cpu_cores()),
                "1" if has_mesh else "0",
                solver_name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=environment,
                limit=1024 * 1024,
            )
            assert job.process.stdout is not None
            while line := await job.process.stdout.readline():
                decoded_line = line.decode("utf-8", errors="replace").rstrip()
                self._emit(
                    job,
                    "log",
                    {"line": decoded_line},
                )
                metrics = parser.feed(decoded_line)
                if metrics is not None:
                    self._emit_metrics(job, metrics, target_end_time)
            job.return_code = await job.process.wait()
            metrics = parser.flush()
            if metrics is not None:
                self._emit_metrics(job, metrics, target_end_time)
            if job.return_code == 0:
                self._set_status(job, JobStatus.COMPLETED)
            else:
                self._set_status(job, JobStatus.FAILED)
                self._emit(
                    job,
                    "log",
                    {"line": f"[openflow] Solver exited with code {job.return_code}."},
                )
        except (OSError, asyncio.SubprocessError) as exc:
            self._emit(job, "log", {"line": f"[openflow] Failed to start solver: {exc}"})
            self._set_status(job, JobStatus.FAILED)
        finally:
            job.finished_at = datetime.now(timezone.utc)
            job.changed.set()

    def _set_status(self, job: SolverJob, status: JobStatus) -> None:
        job.status = status
        self._emit(job, "status", {"status": status.value})
        if status is JobStatus.RUNNING:
            project_status = SolverStatus.RUNNING
        elif status is JobStatus.COMPLETED:
            project_status = SolverStatus.COMPLETED
        elif status is JobStatus.FAILED:
            project_status = SolverStatus.ERROR
        else:
            return
        try:
            self._on_status_change(job.project_id, project_status)
        except (
            OSError,
            ValueError,
            ProjectNotFoundError,
            ProjectConfigurationError,
        ) as exc:
            self._emit(
                job,
                "log",
                {"line": f"[openflow] Could not persist project status: {exc}"},
            )

    @staticmethod
    def _emit(job: SolverJob, kind: EventKind, data: dict[str, object]) -> None:
        job.events.append(SolverEvent(job.next_event_id, kind, data))
        job.next_event_id += 1
        job.changed.set()

    def _emit_metrics(
        self,
        job: SolverJob,
        metrics: dict[str, object],
        target_end_time: float,
    ) -> None:
        current_time = metrics.get("time")
        if not isinstance(current_time, (int, float)):
            return
        elapsed = max(0.0, monotonic() - job.started_monotonic)
        progress = (
            min(100.0, max(0.0, current_time / target_end_time * 100))
            if target_end_time > 0
            else 0.0
        )
        eta = (
            elapsed * max(0.0, target_end_time - current_time) / current_time
            if current_time > 0
            else None
        )
        metrics["progressPercent"] = progress
        metrics["etaSeconds"] = eta
        self._emit(job, "metrics", metrics)

    @staticmethod
    def _clean_previous_outputs(case_dir: Path) -> None:
        resolved_case_dir = case_dir.resolve()
        if case_dir.is_symlink() or not resolved_case_dir.is_dir():
            raise FileNotFoundError(f"Case directory not found: {case_dir}")
        for child in resolved_case_dir.iterdir():
            if child.is_symlink() or not child.is_dir() or child.name == "0":
                continue
            if NUMERIC_DIRECTORY_PATTERN.fullmatch(child.name) or child.name.startswith(
                "processor"
            ):
                shutil.rmtree(child)

    @staticmethod
    def _sse(event_id: int, kind: EventKind, data: dict[str, object]) -> str:
        return (
            f"id: {event_id}\n"
            f"event: {kind}\n"
            f"data: {json.dumps(data, separators=(',', ':'))}\n\n"
        )
