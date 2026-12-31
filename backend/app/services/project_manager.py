from __future__ import annotations

import os
import json
import re
import shutil
import tempfile
import threading
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4
from urllib.parse import quote

from pydantic import ValidationError

from ..schemas import (
    AeroForces,
    Point3D,
    ProjectConfig,
    ProjectCreateRequest,
    ProjectResponse,
    ProjectUpdateRequest,
    SolverStatus,
)
from .openfoam_writer import generate_case

logger = logging.getLogger(__name__)
PROJECT_CONFIG_FILENAME = "case_config.json"
MAX_STL_BYTES = 512 * 1024 * 1024
PROJECT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")


class ProjectNotFoundError(Exception):
    pass


class ProjectAlreadyExistsError(Exception):
    pass


class InvalidProjectError(Exception):
    pass


class InvalidGeometryError(Exception):
    pass


class ProjectConfigurationError(Exception):
    pass


class ProjectManager:
    def __init__(self, projects_root: Path | None = None) -> None:
        configured_root = projects_root or Path(
            os.environ.get("OPENFLOW_PROJECTS_DIR", Path.home() / "OpenFlowProjects")
        )
        self.root = configured_root.expanduser().resolve()
        self._lock = threading.RLock()

    def initialize(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def recover_interrupted_jobs(self) -> None:
        with self._lock:
            self.initialize()
            for case_dir in self.root.iterdir():
                if (
                    case_dir.is_symlink()
                    or not case_dir.is_dir()
                    or not (case_dir / PROJECT_CONFIG_FILENAME).is_file()
                ):
                    continue
                config = self._load_config(case_dir)
                if config.status is SolverStatus.RUNNING:
                    recovered = config.model_copy(
                        update={
                            "status": SolverStatus.ERROR,
                            "updated_at": datetime.now(timezone.utc),
                        }
                    )
                    self._save_config(case_dir, recovered)
                    logger.warning(
                        "Marked interrupted solver job for case %s as error",
                        config.id,
                    )

    def _project_id(self, name: str) -> str:
        project_id = re.sub(r"\s+", "-", name)
        if not PROJECT_ID_PATTERN.fullmatch(project_id) or project_id.endswith("."):
            raise InvalidProjectError(
                "Project name cannot be converted to a safe OpenFOAM case directory."
            )
        return project_id

    def _case_dir(self, project_id: str) -> Path:
        if not PROJECT_ID_PATTERN.fullmatch(project_id) or project_id.endswith("."):
            raise InvalidProjectError("Project ID contains unsupported characters.")
        case_dir = self.root / project_id
        resolved_case_dir = case_dir.resolve()
        if (
            resolved_case_dir.parent != self.root
            or resolved_case_dir.name != project_id
            or case_dir.is_symlink()
        ):
            raise InvalidProjectError("Project path must remain inside the projects directory.")
        if not case_dir.is_dir():
            raise ProjectNotFoundError(f"Project '{project_id}' was not found.")
        if not (case_dir / PROJECT_CONFIG_FILENAME).is_file():
            raise ProjectNotFoundError(f"Project '{project_id}' has no case configuration.")
        return case_dir

    def _load_config(self, case_dir: Path) -> ProjectConfig:
        config_path = case_dir / PROJECT_CONFIG_FILENAME
        try:
            config = ProjectConfig.model_validate_json(
                config_path.read_text(encoding="utf-8")
            )
        except (OSError, ValidationError, ValueError) as exc:
            raise ProjectConfigurationError(
                f"Could not read case configuration at {config_path}: {exc}"
            ) from exc
        if config.id != case_dir.name:
            raise ProjectConfigurationError(
                f"Case identity in {config_path} does not match its directory."
            )
        try:
            ProjectCreateRequest(name=config.name)
        except ValidationError as exc:
            raise ProjectConfigurationError(
                f"Project name in {config_path} is invalid: {exc}"
            ) from exc
        return config

    def _save_config(self, case_dir: Path, config: ProjectConfig) -> None:
        config_path = case_dir / PROJECT_CONFIG_FILENAME
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=case_dir,
                prefix=".case_config-",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                serialized = config.model_dump(by_alias=True, mode="json")
                serialized["endTime"] = config.iterations
                temporary.write(json.dumps(serialized, indent=2))
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, config_path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def _mesh_asset_url(self, project_id: str, filename: str) -> str:
        return (
            f"/api/projects/{quote(project_id, safe='')}/geometry/"
            f"{quote(filename, safe='')}"
        )

    def _to_response(self, case_dir: Path, config: ProjectConfig) -> ProjectResponse:
        mesh_url = config.mesh_url
        if config.mesh_file:
            mesh_url = self._mesh_asset_url(config.id, config.mesh_file)
        return ProjectResponse(
            id=config.id,
            name=config.name,
            path=str(case_dir),
            updatedAt=config.updated_at,
            status=config.status,
            kinematicViscosity=config.kinematic_viscosity,
            flowRegime=config.flow_regime,
            temperatureK=config.temperature_k,
            referenceArea=config.reference_area,
            referenceLength=config.reference_length,
            aeroForces=config.aero_forces,
            iterations=config.iterations,
            writeInterval=config.write_interval,
            timeMode=config.time_mode,
            transientEndTime=config.transient_end_time,
            deltaT=config.delta_t,
            maxCourant=config.max_courant,
            writeIntervalSeconds=config.write_interval_seconds,
            endTime=config.iterations,
            meshUrl=mesh_url,
            domain=config.domain_dimensions,
            domainMin=config.domain_min,
            domainMax=config.domain_max,
            domainCenter=config.domain_center,
            modelTransform=config.model_transform,
            meshResolutionPreset=config.mesh_resolution_preset,
            baseCellSize=config.base_cell_size,
            cellsX=config.cells_x,
            cellsY=config.cells_y,
            cellsZ=config.cells_z,
            surfaceRefinementLevel=config.surface_refinement_level,
            boundaryConditions=config.boundary_conditions,
        )

    def list_projects(self) -> list[ProjectResponse]:
        with self._lock:
            self.initialize()
            projects = []
            for case_dir in self.root.iterdir():
                if (
                    case_dir.is_symlink()
                    or not case_dir.is_dir()
                    or not (case_dir / PROJECT_CONFIG_FILENAME).is_file()
                ):
                    continue
                config = self._load_config(case_dir)
                projects.append(self._to_response(case_dir, config))
            return sorted(projects, key=lambda project: project.updated_at, reverse=True)

    def get_project(self, project_id: str) -> ProjectResponse:
        with self._lock:
            case_dir = self._case_dir(project_id)
            return self._to_response(case_dir, self._load_config(case_dir))

    def get_case_dir(self, project_id: str) -> Path:
        with self._lock:
            return self._case_dir(project_id)

    def project_has_local_mesh(self, project_id: str) -> bool:
        with self._lock:
            case_dir = self._case_dir(project_id)
            config = self._load_config(case_dir)
            if config.mesh_file is None:
                return False
            self.get_geometry_path(project_id, config.mesh_file)
            return True

    def prepare_case(self, project_id: str) -> Path:
        with self._lock:
            case_dir = self._case_dir(project_id)
            config = self._load_config(case_dir)
            generate_case(case_dir, config)
            self._save_config(case_dir, config)
            return case_dir

    def create_project(self, request: ProjectCreateRequest) -> ProjectResponse:
        with self._lock:
            self.initialize()
            name = request.name
            project_id = self._project_id(name)
            case_dir = self.root / project_id
            try:
                case_dir.mkdir()
            except FileExistsError as exc:
                raise ProjectAlreadyExistsError(
                    f"A project already uses the case directory '{project_id}'."
                ) from exc

            now = datetime.now(timezone.utc)
            config = ProjectConfig(
                id=project_id,
                name=name,
                createdAt=now,
                updatedAt=now,
                domainMin=Point3D(x=-6, y=-2, z=-2),
                domainMax=Point3D(x=6, y=2, z=2),
            )
            try:
                generate_case(case_dir, config)
                self._save_config(case_dir, config)
            except Exception:
                shutil.rmtree(case_dir)
                raise
            return self._to_response(case_dir, config)

    def update_project(
        self,
        project_id: str,
        request: ProjectUpdateRequest,
    ) -> ProjectResponse:
        with self._lock:
            case_dir = self._case_dir(project_id)
            current = self._load_config(case_dir)
            provided = request.model_fields_set
            values = current.model_dump()

            if request.domain is not None or request.domain_center is not None:
                center = request.domain_center or current.domain_center
                dimensions = request.domain or current.domain_dimensions
                values["domain_center"] = center.model_dump()
                values["domain_min"] = {
                    axis: getattr(center, axis) - getattr(dimensions, axis) / 2
                    for axis in ("x", "y", "z")
                }
                values["domain_max"] = {
                    axis: getattr(center, axis) + getattr(dimensions, axis) / 2
                    for axis in ("x", "y", "z")
                }

            if request.domain_min is not None:
                values["domain_min"] = request.domain_min.model_dump()
            if request.domain_max is not None:
                values["domain_max"] = request.domain_max.model_dump()
            if request.domain_min is not None or request.domain_max is not None:
                center = {
                    axis: (
                        values["domain_min"][axis]
                        + values["domain_max"][axis]
                    )
                    / 2
                    for axis in ("x", "y", "z")
                }
                values["domain_center"] = center
            if request.model_transform is not None:
                values["model_transform"] = request.model_transform.model_dump()
            if request.boundary_conditions is not None:
                values["boundary_conditions"] = {
                    **current.boundary_conditions,
                    **request.boundary_conditions,
                }
            if request.mesh_resolution_preset is not None:
                values["mesh_resolution_preset"] = request.mesh_resolution_preset
            if request.base_cell_size is not None:
                values["base_cell_size"] = request.base_cell_size
            if request.cells_x is not None:
                values["cells_x"] = request.cells_x
            if request.cells_y is not None:
                values["cells_y"] = request.cells_y
            if request.cells_z is not None:
                values["cells_z"] = request.cells_z
            if request.surface_refinement_level is not None:
                values["surface_refinement_level"] = request.surface_refinement_level
            if request.kinematic_viscosity is not None:
                values["kinematic_viscosity"] = request.kinematic_viscosity
            if request.flow_regime is not None:
                values["flow_regime"] = request.flow_regime
            if request.temperature_k is not None:
                values["temperature_k"] = request.temperature_k
            if "reference_area" in provided:
                values["reference_area"] = request.reference_area
            if "reference_length" in provided:
                values["reference_length"] = request.reference_length
            if request.iterations is not None:
                values["iterations"] = request.iterations
            if request.write_interval is not None:
                values["write_interval"] = request.write_interval
            if request.time_mode is not None:
                values["time_mode"] = request.time_mode
            if request.transient_end_time is not None:
                values["transient_end_time"] = request.transient_end_time
            if request.delta_t is not None:
                values["delta_t"] = request.delta_t
            if request.max_courant is not None:
                values["max_courant"] = request.max_courant
            if request.write_interval_seconds is not None:
                values["write_interval_seconds"] = request.write_interval_seconds
            if "mesh_url" in provided:
                requested_url = request.mesh_url
                stored_mesh_url = (
                    self._mesh_asset_url(project_id, current.mesh_file)
                    if current.mesh_file
                    else None
                )
                if requested_url != stored_mesh_url:
                    values["mesh_file"] = None
                values["mesh_url"] = requested_url

            values["updated_at"] = datetime.now(timezone.utc)
            values["status"] = SolverStatus.READY
            config = ProjectConfig.model_validate(values)
            generate_case(case_dir, config)
            self._save_config(case_dir, config)
            return self._to_response(case_dir, config)

    def set_status(self, project_id: str, status: SolverStatus) -> None:
        with self._lock:
            case_dir = self._case_dir(project_id)
            config = self._load_config(case_dir)
            config = config.model_copy(
                update={"status": status, "updated_at": datetime.now(timezone.utc)}
            )
            self._save_config(case_dir, config)

    def set_aero_forces(
        self,
        project_id: str,
        aero_forces: AeroForces,
    ) -> None:
        with self._lock:
            case_dir = self._case_dir(project_id)
            config = self._load_config(case_dir)
            updated = config.model_copy(
                update={
                    "aero_forces": aero_forces,
                    "updated_at": datetime.now(timezone.utc),
                }
            )
            self._save_config(case_dir, updated)

    def delete_project(self, project_id: str) -> None:
        with self._lock:
            case_dir = self._case_dir(project_id)
            shutil.rmtree(case_dir)

    def get_geometry_path(self, project_id: str, filename: str) -> Path:
        with self._lock:
            case_dir = self._case_dir(project_id)
            if (
                not filename
                or Path(filename).name != filename
                or "/" in filename
                or "\\" in filename
            ):
                raise InvalidGeometryError("Geometry filename is invalid.")
            geometry_dir = case_dir / "constant" / "triSurface"
            geometry_path = geometry_dir / filename
            if geometry_path.resolve().parent != geometry_dir.resolve():
                raise InvalidGeometryError("Geometry path must remain inside triSurface.")
            if not geometry_path.is_file():
                raise ProjectNotFoundError(f"Geometry file '{filename}' was not found.")
            raw_geometry_path = geometry_dir / f"raw_{filename}"
            if raw_geometry_path.is_file():
                return raw_geometry_path
            return geometry_path

    def save_geometry(
        self,
        project_id: str,
        original_filename: str,
        source: BinaryIO,
    ) -> ProjectResponse:
        with self._lock:
            case_dir = self._case_dir(project_id)
            clean_name = original_filename.replace("\\", "/").rsplit("/", 1)[-1]
            if Path(clean_name).suffix.lower() != ".stl":
                raise InvalidGeometryError("Only .stl geometry files are accepted.")
            stem = re.sub(r"[^A-Za-z0-9_-]", "_", Path(clean_name).stem).strip("_-")
            stem = (stem or "geometry")[:80]
            filename = f"{stem}.stl"
            geometry_dir = case_dir / "constant" / "triSurface"
            geometry_dir.mkdir(parents=True, exist_ok=True)
            target = geometry_dir / filename
            raw_target = geometry_dir / f"raw_{filename}"
            if target.exists() or raw_target.exists():
                filename = f"{stem}-{uuid4().hex[:8]}.stl"
                target = geometry_dir / filename
                raw_target = geometry_dir / f"raw_{filename}"

            temporary_path: Path | None = None
            total_bytes = 0
            try:
                with tempfile.NamedTemporaryFile(
                    mode="wb",
                    dir=geometry_dir,
                    prefix=".geometry-",
                    suffix=".tmp",
                    delete=False,
                ) as temporary:
                    temporary_path = Path(temporary.name)
                    while chunk := source.read(1024 * 1024):
                        total_bytes += len(chunk)
                        if total_bytes > MAX_STL_BYTES:
                            raise InvalidGeometryError(
                                f"STL upload exceeds the {MAX_STL_BYTES // (1024 * 1024)} MiB limit."
                            )
                        temporary.write(chunk)
                    if total_bytes == 0:
                        raise InvalidGeometryError("STL upload is empty.")
                    temporary.flush()
                    os.fsync(temporary.fileno())
                os.replace(temporary_path, raw_target)
                temporary_path = None

                current = self._load_config(case_dir)
                config = current.model_copy(
                    update={
                        "mesh_file": filename,
                        "mesh_url": self._mesh_asset_url(project_id, filename),
                        "updated_at": datetime.now(timezone.utc),
                        "status": SolverStatus.READY,
                    }
                )
                generate_case(case_dir, config)
                self._save_config(case_dir, config)
                return self._to_response(case_dir, config)
            finally:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)
