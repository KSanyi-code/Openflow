from __future__ import annotations

import os
import math
import shutil
import struct
import tempfile
from pathlib import Path

from ..schemas import (
    BoundaryCondition,
    BoundaryConditionType,
    DomainFace,
    FlowRegime,
    ModelTransform,
    ProjectConfig,
    TimeMode,
)

FACE_VERTICES: dict[DomainFace, tuple[int, int, int, int]] = {
    DomainFace.MIN_X: (0, 4, 7, 3),
    DomainFace.MAX_X: (1, 2, 6, 5),
    DomainFace.MIN_Y: (0, 1, 5, 4),
    DomainFace.MAX_Y: (3, 7, 6, 2),
    DomainFace.MIN_Z: (0, 3, 2, 1),
    DomainFace.MAX_Z: (4, 5, 6, 7),
}

STL_PATCH_NAME = "stlSurface"


def _foam_header(location: str, object_name: str, class_name: str) -> str:
    return f"""/*--------------------------------*- C++ -*----------------------------------*\\
| OpenFOAM: The Open Source CFD Toolbox                                     |
| Version: 14                                                               |
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    version     2.0;
    format      ascii;
    class       {class_name};
    location    "{location}";
    object      {object_name};
}}

"""


def _number(value: float) -> str:
    return f"{value:.12g}"


def _patch_type(condition: BoundaryCondition) -> str:
    if condition.type is BoundaryConditionType.WALL:
        return "wall"
    if condition.type is BoundaryConditionType.SYMMETRY:
        return "symmetryPlane"
    return "patch"


def _domain_vertices(config: ProjectConfig) -> list[tuple[float, float, float]]:
    dimensions = config.domain_dimensions
    center = config.domain_center
    low = {
        axis: getattr(center, axis) - getattr(dimensions, axis) / 2
        for axis in ("x", "y", "z")
    }
    high = {
        axis: getattr(center, axis) + getattr(dimensions, axis) / 2
        for axis in ("x", "y", "z")
    }
    return [
        (low["x"], low["y"], low["z"]),
        (high["x"], low["y"], low["z"]),
        (high["x"], high["y"], low["z"]),
        (low["x"], high["y"], low["z"]),
        (low["x"], low["y"], high["z"]),
        (high["x"], low["y"], high["z"]),
        (high["x"], high["y"], high["z"]),
        (low["x"], high["y"], high["z"]),
    ]


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(content, encoding="utf-8")
    os.replace(temporary, path)


def _write_block_mesh(case_dir: Path, config: ProjectConfig) -> None:
    vertices = _domain_vertices(config)
    cell_counts = (
        max(1, config.cells_x),
        max(1, config.cells_y),
        max(1, config.cells_z),
    )
    vertex_text = "\n".join(
        f"    ({_number(x)} {_number(y)} {_number(z)})"
        for x, y, z in vertices
    )
    boundary_text = []
    for face, vertex_ids in FACE_VERTICES.items():
        condition = config.boundary_conditions.get(
            face,
            BoundaryCondition(type=BoundaryConditionType.WALL),
        )
        points = " ".join(str(vertex_id) for vertex_id in vertex_ids)
        boundary_text.append(
            f"""    {face.value}
    {{
        type {_patch_type(condition)};
        faces
        (
            ({points})
        );
    }}"""
        )

    content = _foam_header("system", "blockMeshDict", "dictionary") + f"""convertToMeters 1;

vertices
(
{vertex_text}
);

blocks
(
    hex (0 1 2 3 4 5 6 7) ({cell_counts[0]} {cell_counts[1]} {cell_counts[2]}) simpleGrading (1 1 1)
);

edges
(
);

boundary
(
{chr(10).join(boundary_text)}
);

mergePatchPairs
(
);
"""
    _write(case_dir / "system" / "blockMeshDict", content)


def _stl_bounding_box(mesh_path: Path) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    if not mesh_path.is_file():
        raise FileNotFoundError(f"STL mesh not found: {mesh_path}")
    with mesh_path.open("rb") as source:
        header = source.read(84)
        if len(header) != 84:
            raise ValueError(f"Invalid STL mesh: {mesh_path}")
        triangle_count = struct.unpack("<I", header[80:84])[0]
        minimum = [float("inf")] * 3
        maximum = [float("-inf")] * 3
        for _ in range(triangle_count):
            facet = source.read(50)
            if len(facet) != 50:
                raise ValueError(f"Binary STL is truncated: {mesh_path}")
            values = struct.unpack("<12fH", facet)
            for vertex_index in range(3):
                offset = 3 + vertex_index * 3
                for axis in range(3):
                    value = float(values[offset + axis])
                    minimum[axis] = min(minimum[axis], value)
                    maximum[axis] = max(maximum[axis], value)
    if not all(math.isfinite(value) for value in minimum + maximum):
        raise ValueError(f"STL mesh has invalid bounding coordinates: {mesh_path}")
    return tuple(minimum), tuple(maximum)


def _write_control_dict(
    case_dir: Path,
    config: ProjectConfig,
    mesh_present: bool = False,
) -> None:
    solver = (
        "incompressibleFluid"
        if config.flow_regime is FlowRegime.INCOMPRESSIBLE
        else "fluid"
    )
    run_control = (
        f"""endTime         {_number(config.transient_end_time)};
deltaT          {_number(config.delta_t)};
writeControl    adjustableRunTime;
writeInterval   {_number(config.write_interval_seconds)};
adjustTimeStep  yes;
maxCo           {_number(config.max_courant)};"""
        if config.time_mode is TimeMode.TRANSIENT
        else f"""endTime         {config.iterations};
deltaT          1;
writeControl    timeStep;
writeInterval   {config.write_interval};"""
    )
    content = _foam_header("system", "controlDict", "dictionary") + f"""solver          {solver};
startFrom       startTime;
startTime       0;
stopAt          endTime;
{run_control}
purgeWrite      0;
writeFormat     ascii;
writePrecision  8;
writeCompression off;
timeFormat      general;
timePrecision   6;
runTimeModifiable true;
"""
    if mesh_present:
        inlet_velocity = max(
            (
                condition.velocity_magnitude
                for condition in config.boundary_conditions.values()
                if condition.type is BoundaryConditionType.VELOCITY_INLET
            ),
            default=0.0,
        )
        if inlet_velocity > 0:
            mesh_path = case_dir / "constant" / "triSurface" / str(config.mesh_file)
            minimum, maximum = _stl_bounding_box(mesh_path)
            center = tuple((minimum[index] + maximum[index]) / 2 for index in range(3))
            dimensions = tuple(maximum[index] - minimum[index] for index in range(3))
            a_ref = (
                config.reference_area
                if config.reference_area is not None
                else max(dimensions[1] * dimensions[2], 1e-4)
            )
            l_ref = (
                config.reference_length
                if config.reference_length is not None
                else max(dimensions[0], 1e-3)
            )
            rho_setting = "rho;" if config.flow_regime is FlowRegime.COMPRESSIBLE else "rhoInf;"
            content += f"""
functions
{{
    forceCoeffs1
    {{
        type            forceCoeffs;
        libs            ("libforces.so");
        writeControl    timeStep;
        writeInterval   1;
        patches         ({STL_PATCH_NAME});
        rho             {rho_setting}
        rhoInf          1.225;
        CofR            ({_number(center[0])} {_number(center[1])} {_number(center[2])});
        liftDir         (0 0 1);
        dragDir         (1 0 0);
        pitchAxis       (0 1 0);
        magUInf         {_number(inlet_velocity)};
        lRef            {_number(l_ref)};
        Aref            {_number(a_ref)};
    }}
}}
"""
    _write(case_dir / "system" / "controlDict", content)


def _write_fv_schemes(case_dir: Path, config: ProjectConfig) -> None:
    is_steady = config.time_mode is TimeMode.STEADY
    is_compressible = config.flow_regime is FlowRegime.COMPRESSIBLE
    is_steady_compressible = is_steady and is_compressible
    is_steady_incompressible = is_steady and not is_compressible
    is_steady_incompressible = is_steady and not is_compressible
    transient = not is_steady
    compressible = is_compressible
    ddt_scheme = (
        "localEuler"
        if is_steady_compressible
        else "Euler"
        if transient
        else "steadyState"
    )
    velocity_scheme = (
        "Gauss linearUpwind grad(U)"
        if transient
        else "bounded Gauss linearUpwind grad(U)"
    )
    diffusion_scheme = (
        "div(((rho*nuEff)*dev2(T(grad(U)))))"
        if compressible
        else "div((nuEff*dev2(T(grad(U)))))"
    )
    compressible_schemes = (
        """    div(phi,e) bounded Gauss upwind;
    div(phi,h) bounded Gauss upwind;
    div(phi,K) bounded Gauss upwind;
    div(phi,(p|rho)) bounded Gauss upwind;
    div(phid,p) Gauss upwind;
"""
        if compressible
        else ""
    )
    if is_steady_compressible:
        velocity_scheme = "bounded Gauss upwind"
        compressible_schemes = (
            """    div(phi,e) bounded Gauss upwind;
    div(phi,h) bounded Gauss upwind;
    div(phi,K) bounded Gauss upwind;
    div(phi,(p|rho)) bounded Gauss upwind;
    div(phid,p) bounded Gauss upwind;
"""
        )
    content = _foam_header("system", "fvSchemes", "dictionary") + f"""ddtSchemes
{{
    default {ddt_scheme};
}}

gradSchemes
{{
    default         cellLimited Gauss linear 1;
    grad(U)         cellLimited Gauss linear 1;
    grad(p)         cellLimited Gauss linear 1;
}}

divSchemes
{{
    default none;
    div(phi,U) {velocity_scheme};
    div(phi,k) bounded Gauss upwind;
    div(phi,omega) bounded Gauss upwind;
{compressible_schemes}    {diffusion_scheme} Gauss linear;
}}

laplacianSchemes
{{
    default Gauss linear limited 0.5;
}}

interpolationSchemes
{{
    default linear;
}}

snGradSchemes
{{
    default limited 0.5;
}}

fluxRequired
{{
    default no;
    p;
}}

wallDist
{{
    method meshWave;
}}
"""
    _write(case_dir / "system" / "fvSchemes", content)


def _write_fv_solution(case_dir: Path, config: ProjectConfig) -> None:
    is_steady = config.time_mode is TimeMode.STEADY
    is_compressible = config.flow_regime is FlowRegime.COMPRESSIBLE
    is_steady_compressible = is_steady and is_compressible
    is_steady_incompressible = is_steady and not is_compressible
    compressible = is_compressible
    transient = not is_steady
    solved_fields = ("U", "k", "omega")
    field_solvers = []
    for field in solved_fields:
        field_solvers.append(
            f"""    {field}
    {{
        solver smoothSolver;
        smoother symGaussSeidel;
        tolerance 1e-6;
        relTol 0.1;
    }}

    {field}Final
    {{
        ${field};
        relTol 0;
    }}"""
        )
    density_solver = (
        '    "rho.*"\n    {\n        solver diagonal;\n    }\n\n'
        if compressible
        else ""
    )
    energy_solver = (
        '    "(e|h).*"\n'
        "    {\n"
        "        solver smoothSolver;\n"
        "        smoother symGaussSeidel;\n"
        "        tolerance 1e-06;\n"
        "        relTol 0.1;\n"
        "    }\n\n"
        '    "(e|h).*Final"\n'
        "    {\n"
        "        solver smoothSolver;\n"
        "        smoother symGaussSeidel;\n"
        "        tolerance 1e-06;\n"
        "        relTol 0;\n"
        "    }\n\n"
        if compressible
        else ""
    )
    energy_relaxation = (
        "        e 0.3;\n        h 0.3;\n"
        if is_steady_compressible
        else (
            f'        "(e|h)" {"0.7" if transient else "0.5"};\n'
            if compressible
            else ""
        )
    )
    final_relaxation = (
        ""
        if is_steady_incompressible
        else '        "(U|e|h|k|omega)Final" 1.0;'
        if compressible
        else '        "(U|k|omega)Final" 1.0;'
    )
    rho_relaxation = (
        "        rho 0.5;\n"
        if compressible and not transient and not is_steady_compressible
        else ""
    )
    pressure_relaxation = (
        "0.2"
        if is_steady_incompressible
        else "0.15"
        if is_steady_compressible
        else "0.3"
    )
    residual_control = (
        """    residualControl
    {
        p 1e-4;
        U 1e-4;
        "(k|omega|e|h)" 1e-4;
    }
"""
        if not transient
        else ""
    )
    algorithm = (
        "SIMPLE"
        if not transient and not compressible
        else "PIMPLE"
    )
    algorithm_settings = (
        """    nOuterCorrectors 1;
    nCorrectors 2;
    nNonOrthogonalCorrectors 2;
    maxCo 0.8;
    maxDeltaT 10;
    rDeltaTSmoothingCoeff 0.05;
    rDeltaTDampingCoeff 0.5;
"""
        if is_steady_compressible
        else """    nNonOrthogonalCorrectors 2;
"""
        if algorithm == "SIMPLE"
        else """    nOuterCorrectors 1;
    nCorrectors 2;
    nNonOrthogonalCorrectors 2;
"""
    )
    content = _foam_header("system", "fvSolution", "dictionary") + f"""solvers
{{
    p
    {{
        solver PCG;
        preconditioner DIC;
        tolerance 1e-06;
        relTol 0.05;
    }}

    pFinal
    {{
        $p;
        relTol 0;
    }}

    Phi
    {{
        $p;
    }}

{chr(10).join(field_solvers)}

{density_solver}{energy_solver}}}

{algorithm}
{{
{algorithm_settings}{"    momentumPredictor yes;" if transient or is_steady_compressible else ""}
    pRefCell 0;
    pRefValue {"101325" if compressible else "0"};
{residual_control}}}

relaxationFactors
{{
    fields
    {{
        p {pressure_relaxation};
{rho_relaxation}    }}
    equations
    {{
        U {"0.4" if is_steady_incompressible else "0.3" if is_steady_compressible else "0.7" if transient else "0.5"};
{energy_relaxation}        k {"0.3" if is_steady_compressible else "0.7" if transient else "0.5"};
        omega {"0.3" if is_steady_compressible else "0.7" if transient else "0.5"};
{final_relaxation}
    }}
}}
"""
    _write(case_dir / "system" / "fvSolution", content)


def _write_decompose_dict(case_dir: Path) -> None:
    cores = os.cpu_count() or 1
    content = _foam_header("system", "decomposeParDict", "dictionary") + f"""numberOfSubdomains {cores};
method scotch;
"""
    _write(case_dir / "system" / "decomposeParDict", content)


def _condition_field(
    condition: BoundaryCondition,
    field: str,
    flow_regime: FlowRegime,
    face: DomainFace,
    k_init: float,
    omega_init: float,
) -> str:
    condition_type = condition.type
    if field == "U":
        if condition_type is BoundaryConditionType.VELOCITY_INLET:
            inward_normals = {
                DomainFace.MIN_X: (1, 0, 0),
                DomainFace.MAX_X: (-1, 0, 0),
                DomainFace.MIN_Y: (0, 1, 0),
                DomainFace.MAX_Y: (0, -1, 0),
                DomainFace.MIN_Z: (0, 0, 1),
                DomainFace.MAX_Z: (0, 0, -1),
            }
            velocity = tuple(
                component * condition.velocity_magnitude
                for component in inward_normals[face]
            )
            return (
                "type fixedValue;\n"
                f"        value uniform ({_number(velocity[0])} "
                f"{_number(velocity[1])} {_number(velocity[2])});"
            )
        if condition_type is BoundaryConditionType.PRESSURE_INLET:
            return (
                "type pressureInletOutletVelocity;\n"
                "        value uniform (0 0 0);"
            )
        if condition_type is BoundaryConditionType.OUTLET:
            if flow_regime is FlowRegime.INCOMPRESSIBLE:
                return (
                    "type inletOutlet;\n"
                    "        inletValue uniform (0 0 0);\n"
                    "        value uniform (0 0 0);"
                )
            return "type zeroGradient;"
        if condition_type is BoundaryConditionType.SYMMETRY:
            return "type symmetryPlane;"
        return "type noSlip;"

    if field == "p":
        pressure = condition.pressure
        if pressure is None:
            pressure = (
                101325
                if flow_regime is FlowRegime.COMPRESSIBLE
                else 0
            )
        pressure_value = _number(pressure)
        if condition_type is BoundaryConditionType.PRESSURE_INLET:
            if flow_regime is FlowRegime.COMPRESSIBLE:
                return (
                    "type totalPressure;\n"
                    f"        p0 uniform {pressure_value};\n"
                    f"        value uniform {pressure_value};"
                )
            return (
                "type fixedValue;\n"
                f"        value uniform {pressure_value};"
            )
        if condition_type is BoundaryConditionType.OUTLET:
            return (
                "type fixedValue;\n"
                f"        value uniform {pressure_value};"
            )
        if condition_type is BoundaryConditionType.SYMMETRY:
            return "type symmetryPlane;"
        return "type zeroGradient;"

    if field == "k":
        if condition_type in (
            BoundaryConditionType.VELOCITY_INLET,
            BoundaryConditionType.PRESSURE_INLET,
        ):
            return f"type fixedValue;\n        value uniform {_number(k_init)};"
        if condition_type is BoundaryConditionType.WALL:
            return f"type kqRWallFunction;\n        value uniform {_number(k_init)};"
        if condition_type is BoundaryConditionType.SYMMETRY:
            return "type symmetryPlane;"
        if condition_type is BoundaryConditionType.OUTLET:
            return (
                "type inletOutlet;\n"
                f"        inletValue uniform {_number(k_init)};\n"
                f"        value uniform {_number(k_init)};"
            )
        return "type zeroGradient;"

    if field == "omega":
        if condition_type in (
            BoundaryConditionType.VELOCITY_INLET,
            BoundaryConditionType.PRESSURE_INLET,
        ):
            return f"type fixedValue;\n        value uniform {_number(omega_init)};"
        if condition_type is BoundaryConditionType.WALL:
            return f"type omegaWallFunction;\n        value uniform {_number(omega_init)};"
        if condition_type is BoundaryConditionType.SYMMETRY:
            return "type symmetryPlane;"
        if condition_type is BoundaryConditionType.OUTLET:
            return (
                "type inletOutlet;\n"
                f"        inletValue uniform {_number(omega_init)};\n"
                f"        value uniform {_number(omega_init)};"
            )
        return "type zeroGradient;"

    if field == "alphat":
        if condition_type is BoundaryConditionType.SYMMETRY:
            return "type symmetryPlane;"
        if condition_type is BoundaryConditionType.WALL:
            return (
                "type compressible::alphatWallFunction;\n"
                "        Prt 0.85;\n"
                "        value uniform 0;"
            )
        return "type calculated;\n        value uniform 0;"

    if condition_type is BoundaryConditionType.WALL:
        return "type nutkWallFunction;\n        value uniform 0;"
    if condition_type is BoundaryConditionType.SYMMETRY:
        return "type symmetryPlane;"
    return "type calculated;\n        value uniform 0;"


def _write_initial_field(
    case_dir: Path,
    config: ProjectConfig,
    field: str,
    class_name: str,
    dimensions: str,
    internal_value: str,
    mesh_present: bool,
    flow_regime: FlowRegime,
    k_init: float,
    omega_init: float,
) -> None:
    patch_entries = []
    for face in FACE_VERTICES:
        condition = config.boundary_conditions.get(
            face,
            BoundaryCondition(type=BoundaryConditionType.WALL),
        )
        patch_entries.append(
            f"    {face.value}\n    {{\n        "
            f"{_condition_field(condition, field, flow_regime, face, k_init, omega_init)}\n    }}"
        )
    if mesh_present:
        wall_field = _condition_field(
            BoundaryCondition(type=BoundaryConditionType.WALL),
            field,
            flow_regime,
            DomainFace.MIN_X,
            k_init,
            omega_init,
        )
        patch_entries.append(
            f"    {STL_PATCH_NAME}\n    {{\n        {wall_field}\n    }}"
        )

    content = (
        _foam_header("0", field, class_name)
        + f"""dimensions {dimensions};
internalField uniform {internal_value};

boundaryField
{{
{chr(10).join(patch_entries)}
}}
"""
    )
    _write(case_dir / "0" / field, content)


def _write_initial_fields(
    case_dir: Path,
    config: ProjectConfig,
    mesh_present: bool,
) -> None:
    compressible = config.flow_regime is FlowRegime.COMPRESSIBLE
    inlet_velocity = max(
        (
            condition.velocity_magnitude
            for condition in config.boundary_conditions.values()
            if condition.type is BoundaryConditionType.VELOCITY_INLET
        ),
        default=0.0,
    )
    reference_velocity = max(1.0, inlet_velocity)
    dimensions = config.domain_dimensions
    length = max(0.1, min(dimensions.x, dimensions.y, dimensions.z) * 0.1)
    turbulence_intensity = 0.05
    k_init = max(1e-3, 1.5 * (reference_velocity * turbulence_intensity) ** 2)
    omega_init = max(1.0, math.sqrt(k_init) / (0.09**0.25 * length))
    _write_initial_field(
        case_dir,
        config,
        "U",
        "volVectorField",
        "[velocity]",
        "(0 0 0)",
        mesh_present,
        config.flow_regime,
        k_init,
        omega_init,
    )
    _write_initial_field(
        case_dir,
        config,
        "p",
        "volScalarField",
        "[pressure]" if compressible else "[kinematicPressure]",
        "101325" if compressible else "0",
        mesh_present,
        config.flow_regime,
        k_init,
        omega_init,
    )
    _write_initial_field(
        case_dir,
        config,
        "k",
        "volScalarField",
        "[0 2 -2 0 0 0 0]",
        _number(k_init),
        mesh_present,
        config.flow_regime,
        k_init,
        omega_init,
    )
    _write_initial_field(
        case_dir,
        config,
        "omega",
        "volScalarField",
        "[0 0 -1 0 0 0 0]",
        _number(omega_init),
        mesh_present,
        config.flow_regime,
        k_init,
        omega_init,
    )
    _write_initial_field(
        case_dir,
        config,
        "nut",
        "volScalarField",
        "[0 2 -1 0 0 0 0]",
        "0",
        mesh_present,
        config.flow_regime,
        k_init,
        omega_init,
    )
    if compressible:
        _write_initial_field(
            case_dir,
            config,
            "alphat",
            "volScalarField",
            "[dynamicDiffusivity]",
            "0",
            mesh_present,
            config.flow_regime,
            k_init,
            omega_init,
        )
        _write_temperature_field(case_dir, config, mesh_present)
    else:
        (case_dir / "0" / "T").unlink(missing_ok=True)
        (case_dir / "0" / "alphat").unlink(missing_ok=True)


def _write_temperature_field(
    case_dir: Path,
    config: ProjectConfig,
    mesh_present: bool,
) -> None:
    patch_entries = []
    for face in FACE_VERTICES:
        condition = config.boundary_conditions.get(
            face,
            BoundaryCondition(type=BoundaryConditionType.WALL),
        )
        if condition.type in (
            BoundaryConditionType.VELOCITY_INLET,
            BoundaryConditionType.PRESSURE_INLET,
        ):
            boundary = (
                "type fixedValue;\n"
                f"        value uniform {_number(config.temperature_k)};"
            )
        elif condition.type is BoundaryConditionType.SYMMETRY:
            boundary = "type symmetryPlane;"
        else:
            boundary = "type zeroGradient;"
        patch_entries.append(f"    {face.value}\n    {{\n        {boundary}\n    }}")
    if mesh_present:
        patch_entries.append(
            "    stlSurface\n    {\n        type zeroGradient;\n    }"
        )
    content = (
        _foam_header("0", "T", "volScalarField")
        + f"""dimensions [temperature];
internalField uniform {_number(max(config.temperature_k, 200.0))};

boundaryField
{{
{chr(10).join(patch_entries)}
}}
"""
    )
    _write(case_dir / "0" / "T", content)


def _compressible_properties(object_name: str) -> str:
    return _foam_header("constant", object_name, "dictionary") + """thermoType
{
    type hePsiThermo;
    mixture pureMixture;
    transport sutherland;
    thermo hConst;
    equationOfState perfectGas;
    specie specie;
    energy sensibleInternalEnergy;
}

mixture
{
    specie
    {
        molWeight 28.9;
    }
    thermodynamics
    {
        Cp 1005;
        Hf 0;
    }
    transport
    {
        mu 1.8e-05;
        Pr 0.7;
        As 1.458e-06;
        Ts 110.4;
    }
}
"""


def _write_constant_properties(case_dir: Path, config: ProjectConfig) -> None:
    physical_path = case_dir / "constant" / "physicalProperties"
    thermo_path = case_dir / "constant" / "thermophysicalProperties"
    if config.flow_regime is FlowRegime.INCOMPRESSIBLE:
        physical = (
            _foam_header("constant", "physicalProperties", "dictionary")
            + "viscosityModel constant;\n"
            + f"nu {_number(config.kinematic_viscosity)};\n"
        )
        _write(physical_path, physical)
        thermo_path.unlink(missing_ok=True)
    else:
        _write(
            physical_path,
            _compressible_properties("physicalProperties"),
        )
        _write(
            thermo_path,
            _compressible_properties("thermophysicalProperties"),
        )

    turbulence = _foam_header("constant", "momentumTransport", "dictionary") + """simulationType RAS;

RAS
{
    model kOmegaSST;
    turbulence on;
    printCoeffs on;
}
"""
    _write(case_dir / "constant" / "momentumTransport", turbulence)
    inlet_velocity = max(
        (
            condition.velocity_magnitude
            for condition in config.boundary_conditions.values()
            if condition.type is BoundaryConditionType.VELOCITY_INLET
        ),
        default=0.0,
    )
    velocity_constraint = f"""limitVelocity
{{
    type        limitMag;
    cellZone    all;
    field       U;
    max         {_number(max(200.0, inlet_velocity * 3.0))};
}}
"""
    if config.flow_regime is FlowRegime.COMPRESSIBLE:
        constraints = """limitp
{
    type    limitPressure;
    min     10000;
    max     1000000;
}
"""
        is_steady_compressible = config.time_mode is TimeMode.STEADY
        constant_constraints = constraints
        if is_steady_compressible:
            constraints = constraints.replace(
                "type    limitPressure;\n",
                "type    limitPressure;\n    cellZone all;\n",
            )
            constant_constraints = constraints
            temperature_constraint = """limitTemperature
{
    type    limitTemperature;
    cellZone all;
    min     100;
    max     5000;
}
"""
            constraints += temperature_constraint
            constant_constraints += temperature_constraint
            constraints += velocity_constraint
            constant_constraints += velocity_constraint
        else:
            constraints += velocity_constraint
        _write(
            case_dir / "system" / "fvConstraints",
            _foam_header("system", "fvConstraints", "dictionary") + constraints,
        )
        _write(
            case_dir / "constant" / "fvConstraints",
            _foam_header("constant", "fvConstraints", "dictionary")
            + constant_constraints,
        )
    else:
        _write(
            case_dir / "system" / "fvConstraints",
            _foam_header("system", "fvConstraints", "dictionary")
            + velocity_constraint,
        )
        (case_dir / "constant" / "fvConstraints").unlink(missing_ok=True)


def _write_surface_features(
    case_dir: Path,
    mesh_filename: str,
) -> None:
    content = _foam_header("system", "surfaceFeaturesDict", "dictionary") + f"""surfaces
(
    "{mesh_filename}"
);

includedAngle 150;

subsetFeatures
{{
    nonManifoldEdges yes;
    openEdges yes;
}}

trimFeatures
{{
    minElem 0;
    minLen 0;
}}

writeObj yes;
"""
    _write(case_dir / "system" / "surfaceFeaturesDict", content)


def _write_snappy_dict(
    case_dir: Path,
    config: ProjectConfig,
    mesh_filename: str,
) -> None:
    mesh_path = Path(mesh_filename)
    if mesh_path.name != mesh_filename or '"' in mesh_filename:
        raise ValueError("Mesh filename is not safe for an OpenFOAM dictionary")

    center = config.domain_center
    dimensions = config.domain_dimensions
    offsets = [
        min(getattr(dimensions, axis) * 0.05, getattr(dimensions, axis) / 2)
        for axis in ("x", "y", "z")
    ]
    inside_point = (
        center.x - dimensions.x / 2 + offsets[0],
        center.y + dimensions.y / 2 - offsets[1],
        center.z + dimensions.z / 2 - offsets[2],
    )
    feature_name = f"{mesh_path.stem}.eMesh"
    content = _foam_header("system", "snappyHexMeshDict", "dictionary") + f"""#includeEtc "caseDicts/mesh/generation/snappyHexMeshDict.cfg"

castellatedMesh on;
snap on;
addLayers off;

geometry
{{
    {STL_PATCH_NAME}
    {{
        type triSurface;
        file "{mesh_filename}";
    }}
}}

castellatedMeshControls
{{
    features
    (
        {{
            file "{feature_name}";
            level 1;
        }}
    );

    refinementSurfaces
    {{
        {STL_PATCH_NAME}
        {{
            level ({config.surface_refinement_level} {config.surface_refinement_level});
            patchInfo
            {{
                type wall;
            }}
        }}
    }}

    insidePoint ({_number(inside_point[0])} {_number(inside_point[1])} {_number(inside_point[2])});
    nCellsBetweenLevels 3;
    allowFreeStandingZoneFaces true;
}}

snapControls
{{
    nSmoothPatch 3;
    tolerance 2.0;
    nSolveIter 30;
    nRelaxIter 5;
    explicitFeatureSnap true;
    implicitFeatureSnap false;
}}

addLayersControls
{{
    layers {{}}
    relativeSizes true;
    expansionRatio 1.2;
    finalLayerThickness 0.5;
    minThickness 1e-3;
}}

writeFlags
(
);

mergeTolerance 1e-6;
"""
    _write(case_dir / "system" / "snappyHexMeshDict", content)


def _write_mesh_quality_dict(case_dir: Path) -> None:
    content = _foam_header("system", "meshQualityDict", "dictionary") + (
        '#includeEtc "caseDicts/mesh/generation/meshQualityDict.cfg"\n'
    )
    _write(case_dir / "system" / "meshQualityDict", content)


def _transform_point(
    vertex: tuple[float, float, float],
    transform: ModelTransform,
) -> tuple[float, float, float]:
    x = vertex[0] * transform.scale.x
    y = vertex[1] * transform.scale.y
    z = vertex[2] * transform.scale.z

    rx, ry, rz = (
        math.radians(transform.rotation.x),
        math.radians(transform.rotation.y),
        math.radians(transform.rotation.z),
    )
    cos_x, sin_x = math.cos(rx), math.sin(rx)
    cos_y, sin_y = math.cos(ry), math.sin(ry)
    cos_z, sin_z = math.cos(rz), math.sin(rz)

    rotated_x = x * cos_z - y * sin_z
    rotated_y = x * sin_z + y * cos_z
    rotated_z = z
    x = rotated_x * cos_y + rotated_z * sin_y
    rotated_z = -rotated_x * sin_y + rotated_z * cos_y
    y = rotated_y * cos_x - rotated_z * sin_x
    z = rotated_y * sin_x + rotated_z * cos_x

    return (
        x + transform.position.x,
        y + transform.position.y,
        z + transform.position.z,
    )


def _triangle_normal(
    vertices: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ],
) -> tuple[float, float, float]:
    first, second, third = vertices
    edge_a = tuple(second[index] - first[index] for index in range(3))
    edge_b = tuple(third[index] - first[index] for index in range(3))
    normal = (
        edge_a[1] * edge_b[2] - edge_a[2] * edge_b[1],
        edge_a[2] * edge_b[0] - edge_a[0] * edge_b[2],
        edge_a[0] * edge_b[1] - edge_a[1] * edge_b[0],
    )
    length = math.sqrt(sum(component * component for component in normal))
    if length == 0:
        return (0.0, 0.0, 0.0)
    return tuple(component / length for component in normal)


def _write_transformed_triangle(
    output,
    vertices: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ],
    transform: ModelTransform,
) -> None:
    transformed = tuple(_transform_point(vertex, transform) for vertex in vertices)
    normal = _triangle_normal(transformed)
    output.write(
        struct.pack(
            "<12fH",
            *normal,
            *transformed[0],
            *transformed[1],
            *transformed[2],
            0,
        )
    )


def _transform_binary_stl(
    raw_path: Path,
    output,
    triangle_count: int,
    transform: ModelTransform,
) -> None:
    with raw_path.open("rb") as source:
        source.seek(84)
        for _ in range(triangle_count):
            facet = source.read(50)
            if len(facet) != 50:
                raise ValueError(f"Binary STL is truncated: {raw_path}")
            values = struct.unpack("<12fH", facet)
            vertices = (
                (values[3], values[4], values[5]),
                (values[6], values[7], values[8]),
                (values[9], values[10], values[11]),
            )
            _write_transformed_triangle(output, vertices, transform)


def _ascii_vertices(raw_path: Path):
    with raw_path.open("r", encoding="ascii", errors="strict") as source:
        for line in source:
            parts = line.split()
            if parts and parts[0].lower() == "vertex":
                if len(parts) != 4:
                    raise ValueError(f"Invalid vertex record in ASCII STL: {raw_path}")
                try:
                    yield tuple(float(value) for value in parts[1:])
                except ValueError as exc:
                    raise ValueError(
                        f"Invalid vertex coordinate in ASCII STL: {raw_path}"
                    ) from exc


def _transform_ascii_stl(
    raw_path: Path,
    output,
    triangle_count: int,
    transform: ModelTransform,
) -> None:
    vertices = iter(_ascii_vertices(raw_path))
    for _ in range(triangle_count):
        triangle = tuple(next(vertices) for _ in range(3))
        _write_transformed_triangle(output, triangle, transform)


def transform_stl(
    raw_path: Path,
    output_path: Path,
    transform: ModelTransform,
) -> None:
    size = raw_path.stat().st_size
    with raw_path.open("rb") as source:
        header = source.read(84)
    is_binary = False
    triangle_count = 0
    if len(header) == 84:
        triangle_count = struct.unpack("<I", header[80:84])[0]
        is_binary = size == 84 + triangle_count * 50

    if not is_binary:
        vertex_count = sum(1 for _ in _ascii_vertices(raw_path))
        if vertex_count == 0 or vertex_count % 3:
            raise ValueError(f"ASCII STL has an invalid vertex count: {raw_path}")
        triangle_count = vertex_count // 3

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=output_path.parent,
            prefix=f".{output_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as output:
            temporary_path = Path(output.name)
            if is_binary:
                output.write(header[:80])
            else:
                output.write(b"OpenFlow transformed STL".ljust(80, b"\0"))
            output.write(struct.pack("<I", triangle_count))
            if is_binary:
                _transform_binary_stl(raw_path, output, triangle_count, transform)
            else:
                _transform_ascii_stl(raw_path, output, triangle_count, transform)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, output_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def generate_case(case_dir: Path, config: ProjectConfig) -> None:
    """Write the OpenFOAM 14 case dictionaries and initial solution fields."""
    for directory in ("0", "system", "constant", "constant/triSurface"):
        (case_dir / directory).mkdir(parents=True, exist_ok=True)

    mesh_present = False
    if config.mesh_file:
        mesh_path = case_dir / "constant" / "triSurface" / config.mesh_file
        raw_mesh_path = mesh_path.with_name(f"raw_{mesh_path.name}")
        if not mesh_path.is_file() and not raw_mesh_path.is_file():
            raise FileNotFoundError(f"Configured STL mesh not found: {mesh_path}")
        if mesh_path.suffix.lower() != ".stl":
            raise ValueError("Only STL meshes are supported")
        if not raw_mesh_path.is_file():
            shutil.copyfile(mesh_path, raw_mesh_path)
        transform_stl(raw_mesh_path, mesh_path, config.model_transform)
        mesh_present = True
        _write_surface_features(case_dir, mesh_path.name)
        _write_snappy_dict(case_dir, config, mesh_path.name)
        _write_mesh_quality_dict(case_dir)
    else:
        for dictionary in (
            "surfaceFeaturesDict",
            "snappyHexMeshDict",
            "meshQualityDict",
        ):
            (case_dir / "system" / dictionary).unlink(missing_ok=True)

    _write_block_mesh(case_dir, config)
    _write_control_dict(case_dir, config, mesh_present)
    _write_fv_schemes(case_dir, config)
    _write_fv_solution(case_dir, config)
    _write_decompose_dict(case_dir)
    _write_constant_properties(case_dir, config)
    _write_initial_fields(case_dir, config, mesh_present)
