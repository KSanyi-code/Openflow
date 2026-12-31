from __future__ import annotations

import tempfile
import struct
import unittest
from pathlib import Path

from app.schemas import (
    BoundaryCondition,
    BoundaryConditionType,
    DomainFace,
    FlowRegime,
    MeshResolutionPreset,
    ModelTransform,
    Point3D,
    ProjectConfig,
    Scale3D,
    TimeMode,
)
from app.services.openfoam_writer import generate_case, transform_stl


def make_config(
    mesh_file: str | None,
    flow_regime: FlowRegime = FlowRegime.INCOMPRESSIBLE,
    kinematic_viscosity: float = 1.5e-5,
    temperature_k: float = 300.0,
    end_time: int = 1000,
    time_mode: TimeMode = TimeMode.STEADY,
    boundary_conditions: dict[DomainFace, BoundaryCondition] | None = None,
    mesh_resolution_preset: MeshResolutionPreset = MeshResolutionPreset.MEDIUM,
    base_cell_size: float = 0.1,
    cell_counts: tuple[int, int, int] | None = None,
    surface_refinement_level: int = 2,
    domain_center: Point3D | None = None,
    reference_area: float | None = None,
    reference_length: float | None = None,
) -> ProjectConfig:
    values: dict[str, object] = {}
    if domain_center is not None:
        values.update(
            domainMin=Point3D(
                x=domain_center.x - 1,
                y=domain_center.y - 1,
                z=domain_center.z - 1,
            ),
            domainMax=Point3D(
                x=domain_center.x + 1,
                y=domain_center.y + 1,
                z=domain_center.z + 1,
            ),
        )
    if cell_counts is not None:
        values.update(
            cellsX=cell_counts[0],
            cellsY=cell_counts[1],
            cellsZ=cell_counts[2],
        )
    return ProjectConfig(
        id="case-1",
        name="Case 1",
        createdAt="2026-12-28T00:00:00Z",
        updatedAt="2026-12-28T00:00:00Z",
        domainMin=values.pop("domainMin", Point3D(x=-1, y=-1, z=-1)),
        domainMax=values.pop("domainMax", Point3D(x=1, y=1, z=1)),
        meshFile=mesh_file,
        flowRegime=flow_regime,
        kinematicViscosity=kinematic_viscosity,
        temperatureK=temperature_k,
        endTime=end_time,
        timeMode=time_mode,
        meshResolutionPreset=mesh_resolution_preset,
        baseCellSize=base_cell_size,
        surfaceRefinementLevel=surface_refinement_level,
        referenceArea=reference_area,
        referenceLength=reference_length,
        boundaryConditions=boundary_conditions
        or {
            face: BoundaryCondition(
                type=(
                    BoundaryConditionType.VELOCITY_INLET
                    if face is DomainFace.MIN_X
                    else BoundaryConditionType.OUTLET
                    if face is DomainFace.MAX_X
                    else BoundaryConditionType.WALL
                )
            )
            for face in DomainFace
        },
        **(
            {"domainCenter": domain_center}
            if domain_center is not None
            else {}
        ),
        **values,
    )


class OpenFoamWriterTests(unittest.TestCase):
    def test_binary_stl_transform_matches_three_xyz_euler_order(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            raw_path = Path(temporary_directory) / "raw_triangle.stl"
            transformed_path = Path(temporary_directory) / "triangle.stl"
            raw_path.write_bytes(
                b"Triangle fixture".ljust(80, b"\0")
                + struct.pack("<I", 1)
                + struct.pack(
                    "<12fH",
                    0,
                    0,
                    1,
                    1,
                    2,
                    3,
                    4,
                    2,
                    3,
                    1,
                    5,
                    3,
                    0,
                )
            )
            transform = ModelTransform(
                position=Point3D(x=5, y=-2, z=7),
                rotation=Point3D(x=90, y=90, z=90),
                scale=Scale3D(x=2, y=3, z=4),
            )

            transform_stl(raw_path, transformed_path, transform)

            output = transformed_path.read_bytes()

        self.assertEqual(struct.unpack_from("<I", output, 80)[0], 1)
        normal = struct.unpack_from("<3f", output, 84)
        self.assertAlmostEqual(normal[0], 1, places=5)
        self.assertAlmostEqual(normal[1], 0, places=5)
        self.assertAlmostEqual(normal[2], 0, places=5)
        first_vertex = struct.unpack_from("<3f", output, 96)
        self.assertAlmostEqual(first_vertex[0], 17, places=5)
        self.assertAlmostEqual(first_vertex[1], -8, places=5)
        self.assertAlmostEqual(first_vertex[2], 9, places=5)
        self.assertEqual(len(output), 134)

    def test_resolution_presets_generate_proportional_cell_counts(self) -> None:
        expected = {
            MeshResolutionPreset.COARSE: (0.2, 10),
            MeshResolutionPreset.MEDIUM: (0.1, 20),
            MeshResolutionPreset.FINE: (0.05, 40),
            MeshResolutionPreset.ULTRA: (0.025, 80),
        }
        for preset, (cell_size, count) in expected.items():
            with self.subTest(preset=preset.value):
                config = make_config(None, mesh_resolution_preset=preset)
                self.assertEqual(config.base_cell_size, cell_size)
                self.assertEqual(
                    (config.cells_x, config.cells_y, config.cells_z),
                    (count, count, count),
                )

    def test_block_mesh_uses_custom_axis_cell_counts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            config = make_config(
                None,
                mesh_resolution_preset=MeshResolutionPreset.CUSTOM,
                cell_counts=(7, 3, 1),
            )

            generate_case(case_dir, config)

            block_mesh = (case_dir / "system" / "blockMeshDict").read_text()
            self.assertIn(
                "hex (0 1 2 3 4 5 6 7) (7 3 1)",
                block_mesh,
            )

    def test_block_mesh_vertices_follow_domain_center(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            generate_case(
                case_dir,
                make_config(None, domain_center=Point3D(x=10, y=-3, z=2)),
            )
            block_mesh = (case_dir / "system" / "blockMeshDict").read_text()

        self.assertIn(
            "    (9 -4 1)\n"
            "    (11 -4 1)\n"
            "    (11 -2 1)\n"
            "    (9 -2 1)\n"
            "    (9 -4 3)\n"
            "    (11 -4 3)\n"
            "    (11 -2 3)\n"
            "    (9 -2 3)",
            block_mesh,
        )

    def test_incompressible_writer_uses_selected_viscosity(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)

            generate_case(
                case_dir,
                make_config(
                    None,
                    kinematic_viscosity=1e-6,
                    end_time=2500,
                ),
            )

            control_dict = (case_dir / "system" / "controlDict").read_text()
            physical_properties = (
                case_dir / "constant" / "physicalProperties"
            ).read_text()
            self.assertIn("solver          incompressibleFluid;", control_dict)
            self.assertIn("endTime         2500;", control_dict)
            self.assertIn("writeInterval   250;", control_dict)
            self.assertIn("nu 1e-06;", physical_properties)
            self.assertFalse((case_dir / "0" / "T").exists())
            self.assertFalse((case_dir / "0" / "alphat").exists())
            self.assertFalse(
                (case_dir / "constant" / "thermophysicalProperties").exists()
            )

    def test_compressible_writer_creates_absolute_pressure_and_temperature(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)

            generate_case(
                case_dir,
                make_config(
                    None,
                    flow_regime=FlowRegime.COMPRESSIBLE,
                    temperature_k=350,
                ),
            )

            control_dict = (case_dir / "system" / "controlDict").read_text()
            pressure = (case_dir / "0" / "p").read_text()
            temperature = (case_dir / "0" / "T").read_text()
            thermal_diffusivity = (case_dir / "0" / "alphat").read_text()
            thermo = (
                case_dir / "constant" / "thermophysicalProperties"
            ).read_text()
            physical_properties = (
                case_dir / "constant" / "physicalProperties"
            ).read_text()
            fv_schemes = (case_dir / "system" / "fvSchemes").read_text()
            fv_solution = (case_dir / "system" / "fvSolution").read_text()
            self.assertIn("solver          fluid;", control_dict)
            self.assertIn("type hePsiThermo;", thermo)
            self.assertIn("equationOfState perfectGas;", thermo)
            self.assertIn("type hePsiThermo;", physical_properties)
            self.assertIn("div(phi,(p|rho))", fv_schemes)
            self.assertIn('"(e|h).*"', fv_solution)
            self.assertIn("solver PCG;", fv_solution)
            self.assertIn("preconditioner DIC;", fv_solution)
            self.assertNotIn("solver GAMG;", fv_solution)
            self.assertIn("dimensions [pressure];", pressure)
            self.assertIn("internalField uniform 101325;", pressure)
            self.assertIn("value uniform 101325;", pressure)
            self.assertIn("internalField uniform 350;", temperature)
            self.assertIn("value uniform 350;", temperature)
            self.assertIn("minX\n    {\n        type fixedValue;", temperature)
            self.assertIn("maxX\n    {\n        type zeroGradient;", temperature)
            self.assertIn("minY\n    {\n        type zeroGradient;", temperature)
            self.assertIn("dimensions [dynamicDiffusivity];", thermal_diffusivity)
            self.assertIn("type compressible::alphatWallFunction;", thermal_diffusivity)
            self.assertIn("Prt 0.85;", thermal_diffusivity)
            self.assertIn("As 1.458e-06;", thermo)
            self.assertIn("Pr 0.7;", thermo)
            self.assertTrue((case_dir / "system" / "fvConstraints").is_file())
            self.assertTrue((case_dir / "constant" / "fvConstraints").is_file())

    def test_boundary_conditions_generate_face_specific_velocity_and_pressure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            boundaries = {
                DomainFace.MIN_X: BoundaryCondition(
                    type=BoundaryConditionType.VELOCITY_INLET,
                    velocityMagnitude=2,
                ),
                DomainFace.MAX_X: BoundaryCondition(
                    type=BoundaryConditionType.PRESSURE_INLET,
                    pressure=12,
                ),
                DomainFace.MIN_Y: BoundaryCondition(
                    type=BoundaryConditionType.OUTLET,
                    pressure=8,
                ),
                DomainFace.MAX_Y: BoundaryCondition(
                    type=BoundaryConditionType.WALL,
                ),
                DomainFace.MIN_Z: BoundaryCondition(
                    type=BoundaryConditionType.SYMMETRY,
                ),
                DomainFace.MAX_Z: BoundaryCondition(
                    type=BoundaryConditionType.VELOCITY_INLET,
                    velocityMagnitude=0.75,
                ),
            }

            generate_case(
                case_dir,
                make_config(None, boundary_conditions=boundaries),
            )

            velocity = (case_dir / "0" / "U").read_text()
            pressure = (case_dir / "0" / "p").read_text()
            self.assertIn(
                "minX\n    {\n        type fixedValue;\n"
                "        value uniform (2 0 0);",
                velocity,
            )
            self.assertIn(
                "maxZ\n    {\n        type fixedValue;\n"
                "        value uniform (0 0 -0.75);",
                velocity,
            )
            self.assertIn(
                "maxX\n    {\n        type pressureInletOutletVelocity;",
                velocity,
            )
            self.assertIn("minY\n    {\n        type inletOutlet;", velocity)
            self.assertIn("maxY\n    {\n        type noSlip;", velocity)
            self.assertIn("minX\n    {\n        type zeroGradient;", pressure)
            self.assertIn(
                "maxX\n    {\n        type fixedValue;\n"
                "        value uniform 12;",
                pressure,
            )
            self.assertIn(
                "minY\n    {\n        type fixedValue;\n"
                "        value uniform 8;",
                pressure,
            )
            self.assertIn("maxY\n    {\n        type zeroGradient;", pressure)

    def test_compressible_pressure_inlet_uses_total_pressure_and_outlet_default(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            boundaries = {
                DomainFace.MIN_X: BoundaryCondition(
                    type=BoundaryConditionType.PRESSURE_INLET,
                    pressure=120000,
                ),
                DomainFace.MAX_X: BoundaryCondition(
                    type=BoundaryConditionType.OUTLET,
                ),
            }

            generate_case(
                case_dir,
                make_config(
                    None,
                    flow_regime=FlowRegime.COMPRESSIBLE,
                    boundary_conditions=boundaries,
                ),
            )

            pressure = (case_dir / "0" / "p").read_text()
            self.assertIn("minX\n    {\n        type totalPressure;", pressure)
            self.assertIn("p0 uniform 120000;", pressure)
            self.assertIn(
                "maxX\n    {\n        type fixedValue;\n"
                "        value uniform 101325;",
                pressure,
            )

    def test_short_simulation_uses_minimum_write_interval(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            generate_case(case_dir, make_config(None, end_time=5))
            control_dict = (case_dir / "system" / "controlDict").read_text()

            self.assertIn("endTime         5;", control_dict)
            self.assertIn("writeInterval   1;", control_dict)

    def test_transient_incompressible_dictionary_settings(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            generate_case(
                case_dir,
                make_config(
                    None,
                    time_mode=TimeMode.TRANSIENT,
                ),
            )
            control = (case_dir / "system" / "controlDict").read_text()
            schemes = (case_dir / "system" / "fvSchemes").read_text()
            solution = (case_dir / "system" / "fvSolution").read_text()
            constraints = (case_dir / "system" / "fvConstraints").read_text()

        self.assertIn("endTime         1;", control)
        self.assertIn("deltaT          0.001;", control)
        self.assertIn("writeControl    adjustableRunTime;", control)
        self.assertIn("writeInterval   0.1;", control)
        self.assertIn("adjustTimeStep  yes;", control)
        self.assertIn("maxCo           0.8;", control)
        self.assertIn("default Euler;", schemes)
        self.assertIn("div(phi,U) Gauss linearUpwind grad(U);", schemes)
        self.assertIn("div(phi,k) bounded Gauss upwind;", schemes)
        self.assertIn("div(phi,omega) bounded Gauss upwind;", schemes)
        self.assertIn("PIMPLE\n{", solution)
        self.assertIn("nNonOrthogonalCorrectors 2;", solution)
        self.assertIn("momentumPredictor yes;", solution)
        self.assertIn("solver PCG;", solution)
        self.assertNotIn("solver GAMG;", solution)
        self.assert_common_mesh_safe_schemes(schemes)
        self.assertIn("type        limitMag;", constraints)

    def test_steady_incompressible_dictionary_settings(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            generate_case(case_dir, make_config(None, end_time=120))
            schemes = (case_dir / "system" / "fvSchemes").read_text()
            solution = (case_dir / "system" / "fvSolution").read_text()
            constraints = (case_dir / "system" / "fvConstraints").read_text()

        self.assertIn("default steadyState;", schemes)
        self.assertIn(
            "div(phi,U) bounded Gauss linearUpwind grad(U);",
            schemes,
        )
        self.assertIn("SIMPLE\n{", solution)
        self.assertIn("nNonOrthogonalCorrectors 2;", solution)
        self.assertIn("p 1e-4;", solution)
        self.assertIn("pRefValue 0;", solution)
        self.assertIn("solver PCG;", solution)
        self.assertNotIn("solver GAMG;", solution)
        self.assert_common_mesh_safe_schemes(schemes)
        self.assertIn("p 0.2;", solution)
        self.assertIn("U 0.4;", solution)
        self.assertIn("k 0.5;", solution)
        self.assertIn("omega 0.5;", solution)
        self.assertIn("type        limitMag;", constraints)
        self.assertIn("cellZone    all;", constraints)
        self.assertIn("field       U;", constraints)
        self.assertIn("max         200;", constraints)

    def test_transient_compressible_uses_fluid_fields_and_removes_steady_settings(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            generate_case(
                case_dir,
                make_config(
                    None,
                    flow_regime=FlowRegime.COMPRESSIBLE,
                    time_mode=TimeMode.TRANSIENT,
                ),
            )
            control = (case_dir / "system" / "controlDict").read_text()
            schemes = (case_dir / "system" / "fvSchemes").read_text()
            solution = (case_dir / "system" / "fvSolution").read_text()
            temperature = (case_dir / "0" / "T").read_text()
            alphat = (case_dir / "0" / "alphat").read_text()
            constraints = (case_dir / "system" / "fvConstraints").read_text()

        self.assertIn("solver          fluid;", control)
        self.assertIn("default Euler;", schemes)
        self.assertIn("div(phi,h) bounded Gauss upwind;", schemes)
        self.assertIn("div(phi,K) bounded Gauss upwind;", schemes)
        self.assertIn('"(e|h)" 0.7;', solution)
        self.assertIn("momentumPredictor yes;", solution)
        self.assertIn("pRefValue 101325;", solution)
        self.assertIn("internalField uniform 300;", temperature)
        self.assertIn("compressible::alphatWallFunction", alphat)
        self.assertNotIn("rhoMin", solution)
        self.assertNotIn("rhoMax", solution)
        self.assertFalse((case_dir / "0" / "h").exists())
        self.assert_common_mesh_safe_schemes(schemes)
        self.assertIn("type        limitMag;", constraints)

    def test_steady_compressible_uses_temperature_guard_and_conservative_settings(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            generate_case(
                case_dir,
                make_config(
                    None,
                    flow_regime=FlowRegime.COMPRESSIBLE,
                ),
            )
            constraints = (case_dir / "constant" / "fvConstraints").read_text()
            system_constraints = (case_dir / "system" / "fvConstraints").read_text()
            solution = (case_dir / "system" / "fvSolution").read_text()
            schemes = (case_dir / "system" / "fvSchemes").read_text()

        self.assertIn("type    limitPressure;", constraints)
        self.assertIn(
            "limitTemperature\n"
            "{\n"
            "    type    limitTemperature;\n"
            "    cellZone all;\n"
            "    min     100;\n"
            "    max     5000;\n"
            "}",
            constraints,
        )
        self.assertIn("min     100;", system_constraints)
        self.assertIn("max     5000;", system_constraints)
        self.assertIn("cellZone all;", system_constraints)
        self.assertIn("cellZone all;", constraints)
        self.assertIn("type        limitMag;", system_constraints)
        self.assertIn("max         200;", system_constraints)
        self.assertIn("type        limitMag;", constraints)
        self.assertIn("field       U;", constraints)
        self.assertIn("cellZone all;", constraints)
        self.assertIn("solver PCG;", solution)
        self.assertIn("preconditioner DIC;", solution)
        self.assertNotIn("consistent yes;", solution)
        self.assertIn("nOuterCorrectors 1;", solution)
        self.assertIn("nCorrectors 2;", solution)
        self.assertIn("nNonOrthogonalCorrectors 2;", solution)
        self.assertIn("maxCo 0.8;", solution)
        self.assertIn("maxDeltaT 10;", solution)
        self.assertIn("rDeltaTSmoothingCoeff 0.05;", solution)
        self.assertIn("rDeltaTDampingCoeff 0.5;", solution)
        self.assertIn("momentumPredictor yes;", solution)
        self.assertIn("p 0.15;", solution)
        self.assertIn("U 0.3;", solution)
        self.assertIn("e 0.3;", solution)
        self.assertIn("h 0.3;", solution)
        self.assertIn("k 0.3;", solution)
        self.assertIn("omega 0.3;", solution)
        self.assertNotIn("rho 0.05;", solution)
        self.assertNotIn("rho 0.5;", solution)
        for term in ("U", "e", "k", "omega", "K"):
            self.assertIn(
                f"div(phi,{term}) bounded Gauss upwind;",
                schemes,
            )
        self.assertIn("div(phid,p) bounded Gauss upwind;", schemes)
        self.assertIn("default localEuler;", schemes)
        self.assert_common_mesh_safe_schemes(schemes)

    def test_transient_compressible_settings_do_not_get_steady_temperature_guard(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            generate_case(
                case_dir,
                make_config(
                    None,
                    flow_regime=FlowRegime.COMPRESSIBLE,
                    time_mode=TimeMode.TRANSIENT,
                ),
            )
            constraints = (case_dir / "constant" / "fvConstraints").read_text()
            system_constraints = (case_dir / "system" / "fvConstraints").read_text()
            solution = (case_dir / "system" / "fvSolution").read_text()
            schemes = (case_dir / "system" / "fvSchemes").read_text()

        self.assertNotIn("limitTemperature", constraints)
        self.assertNotIn("limitVelocity", constraints)
        self.assertIn("type        limitMag;", system_constraints)
        self.assertIn("cellZone    all;", system_constraints)
        self.assertNotIn("consistent yes;", solution)
        self.assertIn('"(e|h)" 0.7;', solution)
        self.assertIn("p 0.3;", solution)
        self.assertIn("div(phi,U) Gauss linearUpwind grad(U);", schemes)
        self.assertIn("div(phid,p) Gauss upwind;", schemes)
        self.assertIn("default Euler;", schemes)
        self.assert_common_mesh_safe_schemes(schemes)

    def test_velocity_limit_scales_with_velocity_inlet_for_every_mode(self) -> None:
        for time_mode in (TimeMode.STEADY, TimeMode.TRANSIENT):
            for flow_regime in (
                FlowRegime.INCOMPRESSIBLE,
                FlowRegime.COMPRESSIBLE,
            ):
                with self.subTest(time_mode=time_mode, flow_regime=flow_regime):
                    with tempfile.TemporaryDirectory() as temporary_directory:
                        case_dir = Path(temporary_directory)
                        generate_case(
                            case_dir,
                            make_config(
                                None,
                                flow_regime=flow_regime,
                                time_mode=time_mode,
                                boundary_conditions={
                                    DomainFace.MIN_X: BoundaryCondition(
                                        type=BoundaryConditionType.VELOCITY_INLET,
                                        velocityMagnitude=125,
                                    ),
                                },
                            ),
                        )
                        constraints = (
                            case_dir / "system" / "fvConstraints"
                        ).read_text()

                    self.assertIn("type        limitMag;", constraints)
                    self.assertIn("cellZone    all;", constraints)
                    self.assertIn("field       U;", constraints)
                    self.assertIn("max         375;", constraints)

    def assert_common_mesh_safe_schemes(self, schemes: str) -> None:
        self.assertIn("default         cellLimited Gauss linear 1;", schemes)
        self.assertIn("grad(U)         cellLimited Gauss linear 1;", schemes)
        self.assertIn("grad(p)         cellLimited Gauss linear 1;", schemes)
        self.assertIn("default Gauss linear limited 0.5;", schemes)
        self.assertIn("default limited 0.5;", schemes)

    def test_turbulence_fields_use_positive_initial_values_and_wall_functions(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            generate_case(
                case_dir,
                make_config(
                    None,
                    boundary_conditions={
                        DomainFace.MIN_X: BoundaryCondition(
                            type=BoundaryConditionType.VELOCITY_INLET,
                            velocityMagnitude=12,
                        ),
                        DomainFace.MAX_X: BoundaryCondition(
                            type=BoundaryConditionType.OUTLET,
                        ),
                        **{
                            face: BoundaryCondition(type=BoundaryConditionType.WALL)
                            for face in (
                                DomainFace.MIN_Y,
                                DomainFace.MAX_Y,
                                DomainFace.MIN_Z,
                                DomainFace.MAX_Z,
                            )
                        },
                    },
                ),
            )
            turbulence = {
                field: (case_dir / "0" / field).read_text()
                for field in ("k", "omega", "nut")
            }

        self.assertIn("internalField uniform 0.54;", turbulence["k"])
        self.assertIn("type kqRWallFunction;", turbulence["k"])
        self.assertIn("type omegaWallFunction;", turbulence["omega"])
        self.assertIn("internalField uniform ", turbulence["omega"])
        self.assertIn("type nutkWallFunction;", turbulence["nut"])
        self.assertIn("type calculated;", turbulence["nut"])

    def test_mesh_quality_dictionary_is_written_with_snappy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            (case_dir / "constant" / "triSurface").mkdir(parents=True)
            (case_dir / "constant" / "triSurface" / "body.stl").write_text(
                "solid body\n"
                "facet normal 0 0 1\n"
                "outer loop\n"
                "vertex 0 0 0\n"
                "vertex 1 0 0\n"
                "vertex 0 1 0\n"
                "endloop\n"
                "endfacet\n"
                "endsolid body\n",
                encoding="utf-8",
            )

            generate_case(
                case_dir,
                make_config(
                    "body.stl",
                    surface_refinement_level=4,
                    domain_center=Point3D(x=10, y=-3, z=2),
                ),
            )

            mesh_quality_dict = case_dir / "system" / "meshQualityDict"
            content = mesh_quality_dict.read_text(encoding="utf-8")
            self.assertIn('object      meshQualityDict;', content)
            self.assertIn(
                '#includeEtc "caseDicts/mesh/generation/meshQualityDict.cfg"',
                content,
            )
            self.assertTrue(
                (case_dir / "system" / "snappyHexMeshDict").is_file()
            )
            snappy_dict = (
                case_dir / "system" / "snappyHexMeshDict"
            ).read_text(encoding="utf-8")
            self.assertIn("level (4 4);", snappy_dict)
            self.assertIn("insidePoint (9.1 -2.1 2.9);", snappy_dict)

    def test_force_coefficients_function_object_for_transformed_stl(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            tri_surface = case_dir / "constant" / "triSurface"
            tri_surface.mkdir(parents=True)
            mesh_path = tri_surface / "body.stl"
            mesh_path.write_text(
                "solid body\n"
                "facet normal 0 0 1\n"
                "outer loop\n"
                "vertex -1 -1 0\n"
                "vertex 1 -1 0\n"
                "vertex 0 1 0\n"
                "endloop\n"
                "endfacet\n"
                "endsolid body\n",
                encoding="utf-8",
            )

            generate_case(
                case_dir,
                make_config(
                    "body.stl",
                    boundary_conditions={
                        DomainFace.MIN_X: BoundaryCondition(
                            type=BoundaryConditionType.VELOCITY_INLET,
                            velocityMagnitude=40,
                        ),
                    },
                    reference_area=3.5,
                    reference_length=2.0,
                ),
            )
            control = (case_dir / "system" / "controlDict").read_text()

        self.assertIn("forceCoeffs1", control)
        self.assertIn("patches         (stlSurface);", control)
        self.assertIn("rho             rhoInf;", control)
        self.assertIn("magUInf         40;", control)
        self.assertIn("Aref            3.5;", control)
        self.assertIn("lRef            2;", control)

    def test_mesh_quality_dictionary_is_removed_without_snappy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            (case_dir / "system").mkdir(parents=True)
            (case_dir / "system" / "meshQualityDict").write_text(
                "stale", encoding="utf-8"
            )

            generate_case(case_dir, make_config(None))

            self.assertFalse((case_dir / "system" / "meshQualityDict").exists())


if __name__ == "__main__":
    unittest.main()
