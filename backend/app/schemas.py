from __future__ import annotations

import math
from datetime import datetime
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator


class DomainFace(str, Enum):
    MIN_X = "minX"
    MAX_X = "maxX"
    MIN_Y = "minY"
    MAX_Y = "maxY"
    MIN_Z = "minZ"
    MAX_Z = "maxZ"


class BoundaryConditionType(str, Enum):
    VELOCITY_INLET = "velocity_inlet"
    PRESSURE_INLET = "pressure_inlet"
    OUTLET = "outlet"
    WALL = "wall"
    SYMMETRY = "symmetry"


class SolverStatus(str, Enum):
    READY = "ready"
    RUNNING = "running"
    COMPLETED = "completed"
    ERROR = "error"


class FlowRegime(str, Enum):
    INCOMPRESSIBLE = "incompressible"
    COMPRESSIBLE = "compressible"


class TimeMode(str, Enum):
    STEADY = "steady"
    TRANSIENT = "transient"


class MeshResolutionPreset(str, Enum):
    COARSE = "coarse"
    MEDIUM = "medium"
    FINE = "fine"
    ULTRA = "ultra"
    CUSTOM = "custom"


class AeroForces(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    cd: float = Field(allow_inf_nan=False)
    cl: float = Field(allow_inf_nan=False)
    cs: float = Field(allow_inf_nan=False)
    drag_n: float = Field(alias="dragN", allow_inf_nan=False)
    lift_n: float = Field(alias="liftN", allow_inf_nan=False)
    side_n: float = Field(alias="sideN", allow_inf_nan=False)
    reference_area: float = Field(alias="referenceArea", gt=0, allow_inf_nan=False)
    reference_length: float = Field(alias="referenceLength", gt=0, allow_inf_nan=False)


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class SystemStatusResponse(BaseModel):
    openfoam_installed: bool = Field(alias="openfoamInstalled")
    paraview_installed: bool = Field(alias="paraviewInstalled")
    cpu_cores: int = Field(alias="cpuCores", ge=1)


class Point3D(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(allow_inf_nan=False)
    y: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)


class Scale3D(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(default=1, gt=0, allow_inf_nan=False)
    y: float = Field(default=1, gt=0, allow_inf_nan=False)
    z: float = Field(default=1, gt=0, allow_inf_nan=False)


class ModelTransform(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    position: Point3D = Field(default_factory=lambda: Point3D(x=0, y=0, z=0))
    rotation: Point3D = Field(default_factory=lambda: Point3D(x=0, y=0, z=0))
    scale: Scale3D = Field(default_factory=Scale3D)


class DomainDimensions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(gt=0, le=1_000_000, allow_inf_nan=False)
    y: float = Field(gt=0, le=1_000_000, allow_inf_nan=False)
    z: float = Field(gt=0, le=1_000_000, allow_inf_nan=False)


MESH_RESOLUTION_BASE_CELL_SIZES: dict[MeshResolutionPreset, float] = {
    MeshResolutionPreset.COARSE: 0.2,
    MeshResolutionPreset.MEDIUM: 0.1,
    MeshResolutionPreset.FINE: 0.05,
    MeshResolutionPreset.ULTRA: 0.025,
}


def _cells_for_size(length: float, base_cell_size: float) -> int:
    return max(1, round(length / base_cell_size))


class BoundaryCondition(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    type: BoundaryConditionType
    velocity_magnitude: float = Field(
        default=1.0,
        alias="velocityMagnitude",
        ge=0,
        allow_inf_nan=False,
    )
    pressure: float | None = Field(default=None, allow_inf_nan=False)


BoundaryMap = dict[DomainFace, BoundaryCondition]
DEFAULT_BOUNDARY_CONDITIONS: BoundaryMap = {
    DomainFace.MIN_X: BoundaryCondition(type=BoundaryConditionType.VELOCITY_INLET),
    DomainFace.MAX_X: BoundaryCondition(type=BoundaryConditionType.OUTLET),
    DomainFace.MIN_Y: BoundaryCondition(type=BoundaryConditionType.WALL),
    DomainFace.MAX_Y: BoundaryCondition(type=BoundaryConditionType.WALL),
    DomainFace.MIN_Z: BoundaryCondition(type=BoundaryConditionType.WALL),
    DomainFace.MAX_Z: BoundaryCondition(type=BoundaryConditionType.WALL),
}


class ProjectCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[
        str,
        StringConstraints(
            min_length=1,
            max_length=80,
            pattern=r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}$",
        ),
    ]

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: object) -> object:
        if isinstance(value, str):
            trimmed = value.strip()
            if trimmed.endswith((".", " ")):
                raise ValueError("Project name cannot end with a period or space")
            return trimmed
        return value


class ProjectConfig(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    id: str
    name: str
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")
    status: SolverStatus = SolverStatus.READY
    kinematic_viscosity: float = Field(
        default=1.5e-5,
        alias="kinematicViscosity",
        gt=0,
        allow_inf_nan=False,
    )
    flow_regime: FlowRegime = Field(
        default=FlowRegime.INCOMPRESSIBLE,
        alias="flowRegime",
    )
    temperature_k: float = Field(
        default=300.0,
        alias="temperatureK",
        gt=0,
        allow_inf_nan=False,
    )
    iterations: int = Field(default=100, ge=1, le=1_000_000_000)
    write_interval: int = Field(default=10, alias="writeInterval", ge=1)
    time_mode: TimeMode = Field(default=TimeMode.STEADY, alias="timeMode")
    transient_end_time: float = Field(
        default=1.0,
        alias="transientEndTime",
        gt=0,
        allow_inf_nan=False,
    )
    delta_t: float = Field(
        default=0.001,
        alias="deltaT",
        gt=0,
        allow_inf_nan=False,
    )
    max_courant: float = Field(
        default=0.8,
        alias="maxCourant",
        gt=0,
        allow_inf_nan=False,
    )
    write_interval_seconds: float = Field(
        default=0.1,
        alias="writeIntervalSeconds",
        gt=0,
        allow_inf_nan=False,
    )
    reference_area: float | None = Field(
        default=None,
        alias="referenceArea",
        gt=0,
        allow_inf_nan=False,
    )
    reference_length: float | None = Field(
        default=None,
        alias="referenceLength",
        gt=0,
        allow_inf_nan=False,
    )
    aero_forces: AeroForces | None = Field(default=None, alias="aeroForces")
    domain_min: Point3D = Field(alias="domainMin")
    domain_max: Point3D = Field(alias="domainMax")
    domain_center: Point3D = Field(
        default_factory=lambda: Point3D(x=0, y=0, z=0),
        alias="domainCenter",
    )
    model_transform: ModelTransform = Field(
        default_factory=ModelTransform,
        alias="modelTransform",
    )
    mesh_resolution_preset: MeshResolutionPreset = Field(
        default=MeshResolutionPreset.MEDIUM,
        alias="meshResolutionPreset",
    )
    base_cell_size: float = Field(
        default=0.1,
        alias="baseCellSize",
        gt=0,
        le=1_000_000,
        allow_inf_nan=False,
    )
    cells_x: int = Field(default=1, alias="cellsX", ge=1)
    cells_y: int = Field(default=1, alias="cellsY", ge=1)
    cells_z: int = Field(default=1, alias="cellsZ", ge=1)
    surface_refinement_level: int = Field(
        default=2,
        alias="surfaceRefinementLevel",
        ge=1,
        le=4,
    )
    mesh_file: str | None = Field(default=None, alias="meshFile")
    mesh_url: str | None = Field(default=None, alias="meshUrl")
    boundary_conditions: BoundaryMap = Field(
        default_factory=lambda: DEFAULT_BOUNDARY_CONDITIONS.copy(),
        alias="boundaryConditions",
    )

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_case_settings(cls, value: object) -> object:
        if isinstance(value, dict):
            values = value.copy()
            if "iterations" not in values:
                legacy_end_time = values.pop("endTime", values.pop("end_time", None))
                if legacy_end_time is not None:
                    values["iterations"] = legacy_end_time
            else:
                values.pop("endTime", None)
                values.pop("end_time", None)
            if "writeInterval" not in values and "write_interval" not in values:
                iterations = values.get("iterations", values.get("endTime", 100))
                if isinstance(iterations, int) and iterations > 0:
                    values["writeInterval"] = max(1, iterations // 10)
            values.pop("fluidPreset", None)
            values.pop("fluid_preset", None)
            legacy_density = values.pop(
                "cellsPerUnit",
                values.pop("cells_per_unit", None),
            )
            if legacy_density is not None:
                try:
                    legacy_density = float(legacy_density)
                except (TypeError, ValueError) as exc:
                    raise ValueError("cellsPerUnit must be a positive number") from exc
                if not math.isfinite(legacy_density) or legacy_density <= 0:
                    raise ValueError("cellsPerUnit must be a positive number")
            key = (
                "boundaryConditions"
                if "boundaryConditions" in values
                else "boundary_conditions"
            )
            boundaries = values.get(key)
            if isinstance(boundaries, dict):
                legacy_values = {
                    "Inlet": {
                        "type": BoundaryConditionType.VELOCITY_INLET.value,
                    },
                    "Outlet": {"type": BoundaryConditionType.OUTLET.value},
                    "Wall": {"type": BoundaryConditionType.WALL.value},
                    "Symmetry": {"type": BoundaryConditionType.SYMMETRY.value},
                }
                values[key] = {
                    face: legacy_values.get(condition, condition)
                    if isinstance(condition, str)
                    else condition
                    for face, condition in boundaries.items()
                }
            preset_key = (
                "meshResolutionPreset"
                if "meshResolutionPreset" in values
                else "mesh_resolution_preset"
            )
            base_size_key = (
                "baseCellSize"
                if "baseCellSize" in values
                else "base_cell_size"
            )
            preset = values.get(preset_key, MeshResolutionPreset.MEDIUM)
            if legacy_density is not None:
                if preset_key not in values:
                    preset = MeshResolutionPreset.CUSTOM
                    values["meshResolutionPreset"] = preset.value
                if base_size_key not in values:
                    values["baseCellSize"] = 1 / legacy_density
            elif base_size_key not in values:
                preset_value = (
                    preset.value if isinstance(preset, MeshResolutionPreset) else preset
                )
                values["baseCellSize"] = MESH_RESOLUTION_BASE_CELL_SIZES.get(
                    MeshResolutionPreset(preset_value)
                    if preset_value != MeshResolutionPreset.CUSTOM.value
                    else MeshResolutionPreset.MEDIUM,
                    0.1,
                )

            minimum = values.get("domainMin", values.get("domain_min"))
            maximum = values.get("domainMax", values.get("domain_max"))
            center_keys = ("domainCenter", "domain_center")
            if not any(key in values for key in center_keys):
                if minimum is not None and maximum is not None:
                    def coordinate(point: object, axis: str) -> float | None:
                        if isinstance(point, dict):
                            value = point.get(axis)
                        else:
                            value = getattr(point, axis, None)
                        return value if isinstance(value, (int, float)) else None

                    center: dict[str, float] = {}
                    for axis in ("x", "y", "z"):
                        low = coordinate(minimum, axis)
                        high = coordinate(maximum, axis)
                        if low is None or high is None:
                            center.clear()
                            break
                        center[axis] = (low + high) / 2
                    if center:
                        values["domainCenter"] = center
            legacy_density_value = legacy_density
            for axis, cell_key, snake_key in (
                ("x", "cellsX", "cells_x"),
                ("y", "cellsY", "cells_y"),
                ("z", "cellsZ", "cells_z"),
            ):
                if cell_key in values or snake_key in values:
                    continue
                low = getattr(minimum, axis, None)
                high = getattr(maximum, axis, None)
                if isinstance(minimum, dict):
                    low = minimum.get(axis)
                if isinstance(maximum, dict):
                    high = maximum.get(axis)
                if low is None or high is None:
                    continue
                if legacy_density_value is not None:
                    count = max(1, round((high - low) * legacy_density_value))
                else:
                    base_size = values.get(
                        "baseCellSize",
                        values.get("base_cell_size", 0.1),
                    )
                    count = _cells_for_size(high - low, base_size)
                values[cell_key] = count
            return values
        return value

    @property
    def end_time(self) -> int:
        return self.iterations

    @field_validator("mesh_file")
    @classmethod
    def validate_mesh_file(cls, value: str | None) -> str | None:
        if value is not None and (
            value in {".", ".."}
            or "/" in value
            or "\\" in value
            or not value.lower().endswith(".stl")
        ):
            raise ValueError("meshFile must be a safe STL filename")
        return value

    @model_validator(mode="after")
    def validate_domain_bounds(self) -> ProjectConfig:
        for axis in ("x", "y", "z"):
            if getattr(self.domain_max, axis) <= getattr(self.domain_min, axis):
                raise ValueError(f"domainMax.{axis} must be greater than domainMin.{axis}")
        dimensions = self.domain_dimensions
        self.domain_min = Point3D(
            x=self.domain_center.x - dimensions.x / 2,
            y=self.domain_center.y - dimensions.y / 2,
            z=self.domain_center.z - dimensions.z / 2,
        )
        self.domain_max = Point3D(
            x=self.domain_center.x + dimensions.x / 2,
            y=self.domain_center.y + dimensions.y / 2,
            z=self.domain_center.z + dimensions.z / 2,
        )
        if self.mesh_resolution_preset is not MeshResolutionPreset.CUSTOM:
            self.base_cell_size = MESH_RESOLUTION_BASE_CELL_SIZES[
                self.mesh_resolution_preset
            ]
            dimensions = self.domain_dimensions
            self.cells_x = _cells_for_size(dimensions.x, self.base_cell_size)
            self.cells_y = _cells_for_size(dimensions.y, self.base_cell_size)
            self.cells_z = _cells_for_size(dimensions.z, self.base_cell_size)
        return self

    @property
    def domain_dimensions(self) -> DomainDimensions:
        return DomainDimensions(
            x=self.domain_max.x - self.domain_min.x,
            y=self.domain_max.y - self.domain_min.y,
            z=self.domain_max.z - self.domain_min.z,
        )


class ProjectUpdateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    domain: DomainDimensions | None = None
    domain_min: Point3D | None = Field(default=None, alias="domainMin")
    domain_max: Point3D | None = Field(default=None, alias="domainMax")
    domain_center: Point3D | None = Field(default=None, alias="domainCenter")
    model_transform: ModelTransform | None = Field(
        default=None,
        alias="modelTransform",
    )
    mesh_url: str | None = Field(default=None, alias="meshUrl", max_length=2_000)
    boundary_conditions: BoundaryMap | None = Field(
        default=None,
        alias="boundaryConditions",
    )
    mesh_resolution_preset: MeshResolutionPreset | None = Field(
        default=None,
        alias="meshResolutionPreset",
    )
    base_cell_size: float | None = Field(
        default=None,
        alias="baseCellSize",
        gt=0,
        le=1_000_000,
        allow_inf_nan=False,
    )
    cells_x: int | None = Field(default=None, alias="cellsX", ge=1)
    cells_y: int | None = Field(default=None, alias="cellsY", ge=1)
    cells_z: int | None = Field(default=None, alias="cellsZ", ge=1)
    surface_refinement_level: int | None = Field(
        default=None,
        alias="surfaceRefinementLevel",
        ge=1,
        le=4,
    )
    kinematic_viscosity: float | None = Field(
        default=None,
        alias="kinematicViscosity",
        gt=0,
        allow_inf_nan=False,
    )
    flow_regime: FlowRegime | None = Field(default=None, alias="flowRegime")
    temperature_k: float | None = Field(
        default=None,
        alias="temperatureK",
        gt=0,
        allow_inf_nan=False,
    )
    reference_area: float | None = Field(
        default=None,
        alias="referenceArea",
        gt=0,
        allow_inf_nan=False,
    )
    reference_length: float | None = Field(
        default=None,
        alias="referenceLength",
        gt=0,
        allow_inf_nan=False,
    )
    iterations: int | None = Field(default=None, ge=1, le=1_000_000_000)
    write_interval: int | None = Field(default=None, alias="writeInterval", ge=1)
    time_mode: TimeMode | None = Field(default=None, alias="timeMode")
    transient_end_time: float | None = Field(
        default=None,
        alias="transientEndTime",
        gt=0,
        allow_inf_nan=False,
    )
    delta_t: float | None = Field(
        default=None,
        alias="deltaT",
        gt=0,
        allow_inf_nan=False,
    )
    max_courant: float | None = Field(
        default=None,
        alias="maxCourant",
        gt=0,
        allow_inf_nan=False,
    )
    write_interval_seconds: float | None = Field(
        default=None,
        alias="writeIntervalSeconds",
        gt=0,
        allow_inf_nan=False,
    )
    legacy_end_time: int | None = Field(
        default=None,
        alias="endTime",
        ge=1,
        le=1_000_000_000,
    )

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_end_time(cls, value: object) -> object:
        if isinstance(value, dict):
            values = value.copy()
            if "iterations" not in values:
                if "endTime" in values:
                    values["iterations"] = values.pop("endTime")
                elif "end_time" in values:
                    values["iterations"] = values.pop("end_time")
            return values
        return value

    @property
    def end_time(self) -> int | None:
        return self.iterations

    @model_validator(mode="before")
    @classmethod
    def select_custom_for_manual_resolution(cls, value: object) -> object:
        if isinstance(value, dict):
            values = value.copy()
            preset_is_set = any(
                key in values
                for key in ("meshResolutionPreset", "mesh_resolution_preset")
            )
            resolution_is_set = any(
                key in values
                for key in (
                    "baseCellSize",
                    "base_cell_size",
                    "cellsX",
                    "cells_x",
                    "cellsY",
                    "cells_y",
                    "cellsZ",
                    "cells_z",
                )
            )
            if resolution_is_set and not preset_is_set:
                values["meshResolutionPreset"] = MeshResolutionPreset.CUSTOM.value
            return values
        return value

    @field_validator("mesh_url")
    @classmethod
    def validate_mesh_url(cls, value: str | None) -> str | None:
        if value is not None and any(ord(character) < 32 for character in value):
            raise ValueError("meshUrl cannot contain control characters")
        return value or None

    @model_validator(mode="after")
    def validate_domain_bounds(self) -> ProjectUpdateRequest:
        if self.domain_min is not None and self.domain_max is not None:
            for axis in ("x", "y", "z"):
                if getattr(self.domain_max, axis) <= getattr(self.domain_min, axis):
                    raise ValueError(
                        f"domainMax.{axis} must be greater than domainMin.{axis}"
                    )
        return self


class ProjectResponse(BaseModel):
    id: str
    name: str
    path: str
    updated_at: datetime = Field(alias="updatedAt")
    status: SolverStatus
    kinematic_viscosity: float = Field(alias="kinematicViscosity")
    flow_regime: FlowRegime = Field(alias="flowRegime")
    temperature_k: float = Field(alias="temperatureK")
    reference_area: float | None = Field(default=None, alias="referenceArea")
    reference_length: float | None = Field(default=None, alias="referenceLength")
    aero_forces: AeroForces | None = Field(default=None, alias="aeroForces")
    iterations: int
    write_interval: int = Field(alias="writeInterval")
    time_mode: TimeMode = Field(alias="timeMode")
    transient_end_time: float = Field(alias="transientEndTime")
    delta_t: float = Field(alias="deltaT")
    max_courant: float = Field(alias="maxCourant")
    write_interval_seconds: float = Field(alias="writeIntervalSeconds")
    end_time: int = Field(alias="endTime")
    mesh_url: str | None = Field(alias="meshUrl")
    domain: DomainDimensions
    domain_min: Point3D = Field(alias="domainMin")
    domain_max: Point3D = Field(alias="domainMax")
    domain_center: Point3D = Field(alias="domainCenter")
    model_transform: ModelTransform = Field(alias="modelTransform")
    mesh_resolution_preset: MeshResolutionPreset = Field(alias="meshResolutionPreset")
    base_cell_size: float = Field(alias="baseCellSize")
    cells_x: int = Field(alias="cellsX")
    cells_y: int = Field(alias="cellsY")
    cells_z: int = Field(alias="cellsZ")
    surface_refinement_level: int = Field(alias="surfaceRefinementLevel")
    boundary_conditions: BoundaryMap = Field(alias="boundaryConditions")


class GeometryUploadResponse(BaseModel):
    filename: str
    mesh_url: str = Field(alias="meshUrl")


class SolverJobResponse(BaseModel):
    job_id: str = Field(alias="jobId")
    project_id: str = Field(alias="projectId")
    status: JobStatus
    started_at: datetime = Field(alias="startedAt")
    return_code: int | None = Field(default=None, alias="returnCode")
    events_url: str = Field(alias="eventsUrl")


class SolverJobCreatedResponse(BaseModel):
    job_id: str = Field(alias="jobId")
    project_id: str = Field(alias="projectId")
    status: JobStatus
    events_url: str = Field(alias="eventsUrl")
