from __future__ import annotations

import asyncio
import json
import os
import threading
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Deque, Literal
from uuid import uuid4

from ..schemas import JobStatus, SolverJobResponse, SolverStatus
from .project_manager import ProjectConfigurationError, ProjectNotFoundError

OPENFOAM_BASHRC = Path(
    os.environ.get("OPENFOAM_BASHRC", "/opt/openfoam14/etc/bashrc")
)
MAX_RETAINED_EVENTS = 2_000
TERMINAL_JOB_STATUSES = {JobStatus.COMPLETED, JobStatus.FAILED}
EventKind = Literal["log", "status", "reset"]


@dataclass(frozen=True)
class SolverEvent:
    event_id: int
    kind: EventKind
    data: dict[str, str | int]


@dataclass
class SolverJob:
    job_id: str
    project_id: str
    status: JobStatus
    started_at: datetime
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
            while line := await job.process.stdout.readline():
                self._emit(
                    job,
                    "log",
                    {"line": line.decode("utf-8", errors="replace").rstrip()},
                )
            job.return_code = await job.process.wait()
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
    def _emit(job: SolverJob, kind: EventKind, data: dict[str, str | int]) -> None:
        job.events.append(SolverEvent(job.next_event_id, kind, data))
        job.next_event_id += 1
        job.changed.set()

    @staticmethod
    def _sse(event_id: int, kind: EventKind, data: dict[str, str | int]) -> str:
        return (
            f"id: {event_id}\n"
            f"event: {kind}\n"
            f"data: {json.dumps(data, separators=(',', ':'))}\n\n"
        )
