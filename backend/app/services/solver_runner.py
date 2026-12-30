from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Deque, Literal
from uuid import uuid4

from ..schemas import JobStatus, SolverJobResponse, SolverMetrics, SolverStatus
from .project_manager import ProjectConfigurationError, ProjectNotFoundError

OPENFOAM_BASHRC = Path(
    os.environ.get("OPENFOAM_BASHRC", "/opt/openfoam14/etc/bashrc")
)
MAX_RETAINED_EVENTS = 2_000
TERMINAL_JOB_STATUSES = {JobStatus.COMPLETED, JobStatus.FAILED}
EventKind = Literal["log", "status", "reset", "metrics"]

TIME_PATTERN = re.compile(r"^Time = ([0-9eE.+-]+)s?")
COURANT_PATTERN = re.compile(
    r"Courant Number mean: ([0-9eE.+-]+) max: ([0-9eE.+-]+)"
)
RESIDUAL_PATTERN = re.compile(
    r"Solving for (Ux|Uy|Uz|p|p_rgh|k|omega|e|h), "
    r"Initial residual = ([0-9eE.+-]+)"
)


@dataclass
class OpenFOAMLogParser:
    target_end_time: float
    started_at: float = field(default_factory=time.monotonic)
    current_time: float = 0.0
    residuals: dict[str, float] = field(default_factory=dict)
    courant_mean: float | None = None
    courant_max: float | None = None

    def parse_line(self, line: str) -> list[SolverMetrics]:
        events: list[SolverMetrics] = []
        time_match = TIME_PATTERN.match(line)
        if time_match:
            next_time = float(time_match.group(1))
            if self.residuals:
                events.append(self._snapshot())
                self.residuals.clear()
            self.current_time = next_time
            events.append(self._snapshot())
            return events

        courant_match = COURANT_PATTERN.search(line)
        if courant_match:
            self.courant_mean = float(courant_match.group(1))
            self.courant_max = float(courant_match.group(2))
            return events

        residual_match = RESIDUAL_PATTERN.search(line)
        if residual_match:
            self.residuals[residual_match.group(1)] = float(residual_match.group(2))
        return events

    def flush(self) -> SolverMetrics | None:
        if not self.residuals and self.current_time == 0:
            return None
        snapshot = self._snapshot()
        self.residuals.clear()
        return snapshot

    def _snapshot(self) -> SolverMetrics:
        progress = (
            min(100.0, max(0.0, self.current_time / self.target_end_time * 100))
            if self.target_end_time > 0
            else 0.0
        )
        elapsed = max(0.0, time.monotonic() - self.started_at)
        eta = (
            elapsed * max(0.0, self.target_end_time - self.current_time) / self.current_time
            if self.current_time > 0
            else None
        )
        return SolverMetrics(
            time=self.current_time,
            progressPercent=progress,
            etaSeconds=eta,
            residuals=self.residuals.copy(),
            courantMean=self.courant_mean,
            courantMax=self.courant_max,
        )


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
    target_end_time: float = 1.0
    events: Deque[SolverEvent] = field(
        default_factory=lambda: deque(maxlen=MAX_RETAINED_EVENTS)
    )
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    return_code: int | None = None
    finished_at: datetime | None = None
    task: asyncio.Task[None] | None = None
    process: asyncio.subprocess.Process | None = None
    next_event_id: int = 1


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
        target_end_time: float = 1.0,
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

            job = SolverJob(
                job_id=uuid4().hex,
                project_id=project_id,
                status=JobStatus.QUEUED,
                started_at=datetime.now(timezone.utc),
                target_end_time=target_end_time,
            )
            self._jobs[job.job_id] = job
            self._emit(job, "status", {"status": JobStatus.QUEUED.value})
            job.task = asyncio.create_task(
                self._execute(job, case_dir, has_mesh, solver_name)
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
            if job.events and cursor < job.events[0].event_id - 1:
                cursor = job.events[0].event_id - 1
                yield self._sse(
                    cursor,
                    "reset",
                    {"message": "Earlier log events expired; streaming from the oldest retained event."},
                )

            pending = [event for event in job.events if event.event_id > cursor]
            for event in pending:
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
run_step decomposePar -force || exit $?
run_step mpirun --use-hwthread-cpus --oversubscribe -np "$3" foamRun -solver "$5" -parallel || exit $?
run_step reconstructPar || exit $?
"""
        self._set_status(job, JobStatus.RUNNING)
        environment = os.environ.copy()
        environment["HWLOC_COMPONENTS"] = "-gl"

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
            parser = OpenFOAMLogParser(job.target_end_time)
            while line := await job.process.stdout.readline():
                decoded_line = line.decode("utf-8", errors="replace").rstrip()
                self._emit(
                    job,
                    "log",
                    {"line": decoded_line},
                )
                for metrics in parser.parse_line(decoded_line):
                    self._emit(job, "metrics", metrics.model_dump(by_alias=True))
            job.return_code = await job.process.wait()
            final_metrics = parser.flush()
            if final_metrics is not None:
                self._emit(job, "metrics", final_metrics.model_dump(by_alias=True))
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

    @staticmethod
    def _sse(event_id: int, kind: EventKind, data: dict[str, object]) -> str:
        return (
            f"id: {event_id}\n"
            f"event: {kind}\n"
            f"data: {json.dumps(data, separators=(',', ':'))}\n\n"
        )
