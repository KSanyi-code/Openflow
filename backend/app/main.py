from __future__ import annotations

import os
import shutil
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import (
    APIRouter,
    FastAPI,
    File,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from .schemas import (
    FlowRegime,
    GeometryUploadResponse,
    ProjectCreateRequest,
    ProjectResponse,
    ProjectUpdateRequest,
    SolverJobCreatedResponse,
    SolverJobResponse,
    SystemStatusResponse,
)
from .services.project_manager import (
    InvalidGeometryError,
    InvalidProjectError,
    ProjectAlreadyExistsError,
    ProjectConfigurationError,
    ProjectManager,
    ProjectNotFoundError,
)
from .services.solver_runner import OPENFOAM_BASHRC, SolverRunner

project_manager = ProjectManager()
solver_runner = SolverRunner(project_manager.set_status)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    project_manager.initialize()
    project_manager.recover_interrupted_jobs()
    yield


app = FastAPI(
    title="OpenFlow CFD API",
    description="Project, geometry, and OpenFOAM 14 solver services for OpenFlow.",
    version="1.0.0",
    lifespan=lifespan,
)
api = APIRouter(prefix="/api")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Last-Event-ID"],
)


@app.exception_handler(ProjectNotFoundError)
async def project_not_found(_: Request, exc: ProjectNotFoundError) -> Response:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(ProjectAlreadyExistsError)
async def project_already_exists(_: Request, exc: ProjectAlreadyExistsError) -> Response:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidProjectError)
@app.exception_handler(InvalidGeometryError)
async def invalid_request(_: Request, exc: Exception) -> Response:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ProjectConfigurationError)
async def invalid_case_configuration(
    _: Request,
    exc: ProjectConfigurationError,
) -> Response:
    return JSONResponse(status_code=500, content={"detail": str(exc)})


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {
        "status": "ok",
        "openfoam14Available": OPENFOAM_BASHRC.is_file(),
    }


@api.get("/system/status", response_model=SystemStatusResponse)
def system_status() -> SystemStatusResponse:
    return SystemStatusResponse(
        openfoamInstalled=os.path.exists("/opt/openfoam14/etc/bashrc"),
        paraviewInstalled=shutil.which("paraview") is not None,
        cpuCores=os.cpu_count() or 1,
    )


@api.get("/projects", response_model=list[ProjectResponse])
def list_projects() -> list[ProjectResponse]:
    return project_manager.list_projects()


@api.post(
    "/projects",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_project(request: ProjectCreateRequest) -> ProjectResponse:
    return project_manager.create_project(request)


@api.get("/projects/{project_id}", response_model=ProjectResponse)
def get_project(project_id: str) -> ProjectResponse:
    return project_manager.get_project(project_id)


@api.patch("/projects/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: str,
    request: ProjectUpdateRequest,
) -> ProjectResponse:
    if solver_runner.has_active_job(project_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A running solver job prevents project changes.",
        )
    return project_manager.update_project(project_id, request)


@api.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str) -> Response:
    if solver_runner.has_active_job(project_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A running solver job prevents project deletion.",
        )
    project_manager.delete_project(project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@api.post(
    "/projects/{project_id}/geometry",
    response_model=GeometryUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_geometry(
    project_id: str,
    file: UploadFile = File(...),
) -> GeometryUploadResponse:
    if solver_runner.has_active_job(project_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A running solver job prevents geometry changes.",
        )
    project = project_manager.save_geometry(
        project_id,
        file.filename or "",
        file.file,
    )
    return GeometryUploadResponse(
        filename=Path(project.mesh_url or "").name,
        meshUrl=project.mesh_url or "",
    )


@api.get("/projects/{project_id}/geometry/{filename}")
def get_geometry(project_id: str, filename: str) -> FileResponse:
    geometry_path = project_manager.get_geometry_path(project_id, filename)
    return FileResponse(
        geometry_path,
        media_type="model/stl",
        filename=geometry_path.name,
        content_disposition_type="inline",
    )


@api.post(
    "/projects/{project_id}/run",
    response_model=SolverJobCreatedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def run_project(project_id: str) -> SolverJobCreatedResponse:
    if solver_runner.has_active_job(project_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A solver job is already active for this project.",
        )
    if not OPENFOAM_BASHRC.is_file():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"OpenFOAM environment not found: {OPENFOAM_BASHRC}",
        )

    case_dir = project_manager.get_case_dir(project_id)
    has_mesh = project_manager.project_has_local_mesh(project_id)
    project = project_manager.get_project(project_id)
    solver_name = (
        "incompressibleFluid"
        if project.flow_regime is FlowRegime.INCOMPRESSIBLE
        else "fluid"
    )
    try:
        job = solver_runner.create_job(
            project_id,
            case_dir,
            has_mesh,
            solver_name,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return SolverJobCreatedResponse(
        jobId=job.job_id,
        projectId=project_id,
        status=job.status,
        eventsUrl=f"/api/jobs/{job.job_id}/events",
    )


@api.get("/jobs/{job_id}", response_model=SolverJobResponse)
def get_solver_job(job_id: str) -> SolverJobResponse:
    try:
        job = solver_runner.get_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return solver_runner.to_response(job, f"/api/jobs/{job_id}/events")


@api.get("/jobs/{job_id}/events")
async def stream_solver_events(
    job_id: str,
    request: Request,
) -> StreamingResponse:
    try:
        solver_runner.get_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    header_event_id = request.headers.get("last-event-id")
    try:
        last_event_id = int(header_event_id) if header_event_id else 0
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Last-Event-ID must be a non-negative integer.",
        ) from exc
    if last_event_id < 0:
        raise HTTPException(
            status_code=400,
            detail="Last-Event-ID must be a non-negative integer.",
        )

    return StreamingResponse(
        solver_runner.stream_events(job_id, last_event_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@api.post("/projects/{project_id}/open-paraview")
def open_project_in_paraview(project_id: str) -> dict[str, str | int]:
    case_dir = project_manager.get_case_dir(project_id)
    case_file = case_dir / "case.foam"
    case_file.touch(exist_ok=True)

    try:
        probe = subprocess.run(
            [
                "bash",
                "-lc",
                'source "$1" >/dev/null 2>&1 && command -v paraview',
                "openflow-paraview",
                str(OPENFOAM_BASHRC),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Timed out while locating ParaView in the OpenFOAM environment.",
        ) from exc

    executable = probe.stdout.strip()
    if probe.returncode != 0 or not executable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ParaView is not available in the OpenFOAM environment.",
        )

    process = subprocess.Popen(
        [
            "bash",
            "-lc",
            'source "$1" >/dev/null 2>&1 && exec "$2" "$3"',
            "openflow-paraview",
            str(OPENFOAM_BASHRC),
            executable,
            str(case_file),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,
    )
    return {"status": "started", "pid": process.pid, "caseFile": str(case_file)}


app.include_router(api)
