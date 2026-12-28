from __future__ import annotations

import os
from pathlib import Path

from ..schemas import (
    BoundaryCondition,
    BoundaryConditionType,
    DomainFace,
    FlowRegime,
    ProjectConfig,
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
    low = config.domain_min
    high = config.domain_max
    return [
        (low.x, low.y, low.z),
        (high.x, low.y, low.z),
        (high.x, high.y, low.z),
        (low.x, high.y, low.z),
        (low.x, low.y, high.z),
        (high.x, low.y, high.z),
        (high.x, high.y, high.z),
        (low.x, high.y, high.z),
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


def _write_control_dict(case_dir: Path, config: ProjectConfig) -> None:
    solver = (
        "incompressibleFluid"
        if config.flow_regime is FlowRegime.INCOMPRESSIBLE
        else "fluid"
    )
    content = _foam_header("system", "controlDict", "dictionary") + f"""solver          {solver};
startFrom       startTime;
startTime       0;
stopAt          endTime;
endTime         {config.end_time};
deltaT          1;
writeControl    timeStep;
writeInterval   {max(1, config.end_time // 10)};
purgeWrite      0;
writeFormat     ascii;
writePrecision  8;
writeCompression off;
timeFormat      general;
timePrecision   6;
runTimeModifiable true;
"""
    _write(case_dir / "system" / "controlDict", content)


def _write_fv_schemes(case_dir: Path, config: ProjectConfig) -> None:
    if config.flow_regime is FlowRegime.COMPRESSIBLE:
        content = _foam_header("system", "fvSchemes", "dictionary") + """ddtSchemes
{
    default steadyState;
}

gradSchemes
{
    default Gauss linear;
    limited cellLimited Gauss linear 1;
    grad(U) $limited;
    grad(k) $limited;
    grad(omega) $limited;
    grad(epsilon) $limited;
}

divSchemes
{
    default none;
    div(phi,U) bounded Gauss linearUpwind limited;
    turbulence bounded Gauss limitedLinear 1;
    div(phi,k) $turbulence;
    div(phi,omega) $turbulence;
    div(phi,epsilon) $turbulence;
    div(phi,e) $turbulence;
    div(phi,h) $turbulence;
    div(phi,K) $turbulence;
    div(phi,Ekp) $turbulence;
    div(phid,p) Gauss upwind;
    div(phi,(p|rho)) bounded Gauss upwind;
    div(((rho*nuEff)*dev2(T(grad(U))))) Gauss linear;
}

laplacianSchemes
{
    default Gauss linear corrected;
}

interpolationSchemes
{
    default linear;
}

snGradSchemes
{
    default corrected;
}

fluxRequired
{
    default no;
    p;
}

wallDist
{
    method meshWave;
}
"""
    else:
        content = _foam_header("system", "fvSchemes", "dictionary") + """ddtSchemes
{
    default steadyState;
}

gradSchemes
{
    default Gauss linear;
    limited cellLimited Gauss linear 1;
    grad(U) $limited;
    grad(k) $limited;
    grad(omega) $limited;
}

divSchemes
{
    default none;
    div(phi,U) bounded Gauss linearUpwind limited;
    turbulence bounded Gauss limitedLinear 1;
    div(phi,k) $turbulence;
    div(phi,omega) $turbulence;
    div(phi,epsilon) $turbulence;
    div((nuEff*dev2(T(grad(U))))) Gauss linear;
}

laplacianSchemes
{
    default Gauss linear corrected;
}

interpolationSchemes
{
    default linear;
}

snGradSchemes
{
    default corrected;
}

wallDist
{
    method meshWave;
}
"""
    _write(case_dir / "system" / "fvSchemes", content)


def _write_fv_solution(case_dir: Path, config: ProjectConfig) -> None:
    if config.flow_regime is FlowRegime.COMPRESSIBLE:
        content = _foam_header("system", "fvSolution", "dictionary") + """solvers
{
    p
    {
        solver GAMG;
        smoother GaussSeidel;
        tolerance 1e-6;
        relTol 0.1;
    }

    pFinal
    {
        $p;
        relTol 0;
    }

    Phi
    {
        $p;
    }

    "(rho|U|k|omega|epsilon|e|h)"
    {
        solver smoothSolver;
        smoother symGaussSeidel;
        tolerance 1e-6;
        relTol 0.1;
    }

    "(rho|U|k|omega|epsilon|e|h)Final"
    {
        solver smoothSolver;
        smoother symGaussSeidel;
        tolerance 1e-6;
        relTol 0;
    }
}

PIMPLE
{
    nNonOrthogonalCorrectors 0;
    residualControl
    {
        p 1e-4;
        U 1e-4;
        "(k|omega|epsilon|e|h)" 1e-4;
    }
}

relaxationFactors
{
    fields
    {
        p 0.3;
        rho 0.01;
    }
    equations
    {
        U 0.7;
        "(e|h)" 0.7;
        "(k|epsilon|omega)" 0.7;
    }
}
"""
    else:
        content = _foam_header("system", "fvSolution", "dictionary") + """solvers
{
    p
    {
        solver GAMG;
        smoother GaussSeidel;
        tolerance 1e-6;
        relTol 0.1;
    }

    pFinal
    {
        $p;
        relTol 0;
    }

    Phi
    {
        $p;
    }

    "(U|k|omega|epsilon)"
    {
        solver smoothSolver;
        smoother symGaussSeidel;
        tolerance 1e-6;
        relTol 0.1;
    }

    "(U|k|omega|epsilon)Final"
    {
        $U;
        relTol 0;
    }
}

PIMPLE
{
    nNonOrthogonalCorrectors 0;
    residualControl
    {
        p 1e-4;
        U 1e-4;
        "(k|omega|epsilon)" 1e-4;
    }
    pRefCell 0;
    pRefValue 0;
}

relaxationFactors
{
    fields
    {
        p 0.3;
    }
    equations
    {
        U 0.7;
        "(k|omega|epsilon)" 0.7;
    }
}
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
            return "type fixedValue;\n        value uniform 0.00375;"
        if condition_type is BoundaryConditionType.WALL:
            return "type kqRWallFunction;\n        value uniform 0.00375;"
        if condition_type is BoundaryConditionType.SYMMETRY:
            return "type symmetryPlane;"
        return "type zeroGradient;"

    if field == "omega":
        if condition_type in (
            BoundaryConditionType.VELOCITY_INLET,
            BoundaryConditionType.PRESSURE_INLET,
        ):
            return "type fixedValue;\n        value uniform 1;"
        if condition_type is BoundaryConditionType.WALL:
            return "type omegaWallFunction;\n        value uniform 1;"
        if condition_type is BoundaryConditionType.SYMMETRY:
            return "type symmetryPlane;"
        return "type zeroGradient;"

    if field == "alphat":
        return "type zeroGradient;"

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
) -> None:
    patch_entries = []
    for face in FACE_VERTICES:
        condition = config.boundary_conditions.get(
            face,
            BoundaryCondition(type=BoundaryConditionType.WALL),
        )
        patch_entries.append(
            f"    {face.value}\n    {{\n        "
            f"{_condition_field(condition, field, flow_regime, face)}\n    }}"
        )
    if mesh_present:
        wall_field = _condition_field(
            BoundaryCondition(type=BoundaryConditionType.WALL),
            field,
            flow_regime,
            DomainFace.MIN_X,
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
    _write_initial_field(
        case_dir,
        config,
        "U",
        "volVectorField",
        "[velocity]",
        "(0 0 0)",
        mesh_present,
        config.flow_regime,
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
    )
    _write_initial_field(
        case_dir,
        config,
        "k",
        "volScalarField",
        "[0 2 -2 0 0 0 0]",
        "0.00375",
        mesh_present,
        config.flow_regime,
    )
    _write_initial_field(
        case_dir,
        config,
        "omega",
        "volScalarField",
        "[0 0 -1 0 0 0 0]",
        "1",
        mesh_present,
        config.flow_regime,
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
internalField uniform {_number(config.temperature_k)};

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
    transport const;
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
        mu 1.82e-05;
        Pr 0.71;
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
}
"""
    _write(case_dir / "constant" / "momentumTransport", turbulence)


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

    low = config.domain_min
    dimensions = config.domain_dimensions
    offsets = [
        min(getattr(dimensions, axis) * 0.05, getattr(dimensions, axis) / 2)
        for axis in ("x", "y", "z")
    ]
    inside_point = (
        low.x + offsets[0],
        low.y + offsets[1],
        low.z + offsets[2],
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


def generate_case(case_dir: Path, config: ProjectConfig) -> None:
    """Write the OpenFOAM 14 case dictionaries and initial solution fields."""
    for directory in ("0", "system", "constant", "constant/triSurface"):
        (case_dir / directory).mkdir(parents=True, exist_ok=True)

    mesh_present = False
    if config.mesh_file:
        mesh_path = case_dir / "constant" / "triSurface" / config.mesh_file
        if not mesh_path.is_file():
            raise FileNotFoundError(f"Configured STL mesh not found: {mesh_path}")
        if mesh_path.suffix.lower() != ".stl":
            raise ValueError("Only STL meshes are supported")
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
    _write_control_dict(case_dir, config)
    _write_fv_schemes(case_dir, config)
    _write_fv_solution(case_dir, config)
    _write_decompose_dict(case_dir)
    _write_constant_properties(case_dir, config)
    _write_initial_fields(case_dir, config, mesh_present)
