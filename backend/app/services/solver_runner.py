from __future__ import annotations

import asyncio
import json
import math
import os
import re
import shutil
import struct
import threading
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from typing import Callable, Literal
from uuid import uuid4

from ..schemas import AeroForces, JobStatus, SolverJobResponse, SolverStatus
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
        on_aero_forces_change: Callable[[str, AeroForces], None] | None = None,
    ) -> None:
        self._on_status_change = on_status_change
        self._on_aero_forces_change = on_aero_forces_change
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
        inlet_velocity: float = 0.0,
        reference_area: float | None = None,
        reference_length: float | None = None,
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
                    inlet_velocity,
                    reference_area,
                    reference_length,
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
        inlet_velocity: float = 0.0,
        reference_area_override: float | None = None,
        reference_length_override: float | None = None,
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
        latest_aero: AeroForces | None = None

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
                if has_mesh and inlet_velocity > 0:
                    aero = self._read_latest_aero_forces(
                        case_dir,
                        inlet_velocity,
                        reference_area_override,
                        reference_length_override,
                    )
                    if aero is not None and (
                        latest_aero is None
                        or aero.model_dump() != latest_aero.model_dump()
                    ):
                        latest_aero = aero
                        self._emit(
                            job,
                            "metrics",
                            {"aeroForces": aero.model_dump(by_alias=True, mode="json")},
                        )
            job.return_code = await job.process.wait()
            metrics = parser.flush()
            if metrics is not None:
                self._emit_metrics(job, metrics, target_end_time)
            if has_mesh and inlet_velocity > 0:
                final_aero = self._read_latest_aero_forces(
                    case_dir,
                    inlet_velocity,
                    reference_area_override,
                    reference_length_override,
                )
                if final_aero is not None:
                    latest_aero = final_aero
                    self._emit(
                        job,
                        "metrics",
                        {"aeroForces": final_aero.model_dump(by_alias=True, mode="json")},
                    )
            if job.return_code == 0:
                if latest_aero is not None and self._on_aero_forces_change is not None:
                    try:
                        self._on_aero_forces_change(job.project_id, latest_aero)
                    except (
                        OSError,
                        ValueError,
                        ProjectNotFoundError,
                        ProjectConfigurationError,
                    ) as exc:
                        self._emit(
                            job,
                            "log",
                            {"line": f"[openflow] Could not persist aerodynamic forces: {exc}"},
                        )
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

    def _read_latest_aero_forces(
        self,
        case_dir: Path,
        inlet_velocity: float,
        reference_area_override: float | None,
        reference_length_override: float | None,
    ) -> AeroForces | None:
        post_processing = case_dir / "postProcessing" / "forceCoeffs1"
        if not post_processing.is_dir():
            return None

        candidates: list[Path] = []
        for path in post_processing.rglob("*"):
            if path.is_file() and path.name in ("coefficient.dat", "forceCoeffs.dat"):
                candidates.append(path)
        if not candidates:
            return None
        coefficient_file = max(candidates, key=lambda path: path.stat().st_mtime)

        try:
            lines = coefficient_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return None

        headers: list[str] | None = None
        latest_row: list[str] | None = None
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("#"):
                header = stripped.lstrip("#").strip()
                if header and any(name in header.lower() for name in ("cd", "cl", "cs")):
                    headers = header.split()
                continue
            if stripped:
                values = stripped.split()
                if values:
                    latest_row = values
        if headers is None or latest_row is None:
            return None

        normalized_headers = [
            header.lower().strip().strip("()[]")
            for header in headers
        ]
        try:
            cd_index = next(
                index for index, header in enumerate(normalized_headers)
                if header == "cd"
            )
            cl_index = next(
                index for index, header in enumerate(normalized_headers)
                if header == "cl"
            )
            cs_index = next(
                (index for index, header in enumerate(normalized_headers) if header == "cs"),
                None,
            )
            cd = float(latest_row[cd_index])
            cl = float(latest_row[cl_index])
            cs = float(latest_row[cs_index]) if cs_index is not None else 0.0
        except (StopIteration, IndexError, ValueError):
            return None
        if not all(math.isfinite(value) for value in (cd, cl, cs)):
            return None

        dimensions = self._stl_aero_dimensions(case_dir)
        if dimensions is None:
            reference_area = reference_area_override
            reference_length = reference_length_override
            if reference_area is None or reference_length is None:
                return None
        else:
            dim_x, dim_y, dim_z = dimensions
            reference_area = (
                reference_area_override
                if reference_area_override is not None
                else max(dim_y * dim_z, 1e-4)
            )
            reference_length = (
                reference_length_override
                if reference_length_override is not None
                else max(dim_x, 1e-3)
            )

        dynamic_pressure_scale = 0.5 * 1.225 * inlet_velocity**2 * reference_area
        try:
            return AeroForces(
                cd=cd,
                cl=cl,
                cs=cs,
                dragN=dynamic_pressure_scale * cd,
                liftN=dynamic_pressure_scale * cl,
                sideN=dynamic_pressure_scale * cs,
                referenceArea=reference_area,
                referenceLength=reference_length,
            )
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _stl_aero_dimensions(case_dir: Path) -> tuple[float, float, float] | None:
        tri_surface = case_dir / "constant" / "triSurface"
        if not tri_surface.is_dir():
            return None
        mesh_files = [
            path
            for path in tri_surface.glob("*.stl")
            if not path.name.startswith("raw_")
        ]
        if not mesh_files:
            return None
        mesh_path = mesh_files[0]
        try:
            with mesh_path.open("rb") as source:
                header = source.read(84)
                if len(header) != 84:
                    return None
                triangle_count = struct.unpack("<I", header[80:84])[0]
                minimum = [float("inf")] * 3
                maximum = [float("-inf")] * 3
                for _ in range(triangle_count):
                    facet = source.read(50)
                    if len(facet) != 50:
                        return None
                    values = struct.unpack("<12fH", facet)
                    for vertex_index in range(3):
                        offset = 3 + vertex_index * 3
                        for axis in range(3):
                            value = float(values[offset + axis])
                            minimum[axis] = min(minimum[axis], value)
                            maximum[axis] = max(maximum[axis], value)
        except (OSError, struct.error):
            return None
        if not all(math.isfinite(value) for value in minimum + maximum):
            return None
        return tuple(maximum[axis] - minimum[axis] for axis in range(3))

    @staticmethod
    def _clean_previous_outputs(case_dir: Path) -> None:
        resolved_case_dir = case_dir.resolve()
        if case_dir.is_symlink() or not resolved_case_dir.is_dir():
            raise FileNotFoundError(f"Case directory not found: {case_dir}")
        for child in resolved_case_dir.iterdir():
            if child.is_symlink() or not child.is_dir() or child.name == "0":
                continue
            if (
                NUMERIC_DIRECTORY_PATTERN.fullmatch(child.name)
                or child.name.startswith("processor")
                or child.name == "postProcessing"
            ):
                shutil.rmtree(child)

    @staticmethod
    def _sse(event_id: int, kind: EventKind, data: dict[str, object]) -> str:
        return (
            f"id: {event_id}\n"
            f"event: {kind}\n"
            f"data: {json.dumps(data, separators=(',', ':'))}\n\n"
        )
