from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.schemas import (
    BoundaryCondition,
    BoundaryConditionType,
    DomainFace,
    FlowRegime,
    MeshResolutionPreset,
    Point3D,
    ProjectConfig,
)
from app.services.openfoam_writer import generate_case


def make_config(
    mesh_file: str | None,
    flow_regime: FlowRegime = FlowRegime.INCOMPRESSIBLE,
    kinematic_viscosity: float = 1.5e-5,
    temperature_k: float = 300.0,
    end_time: int = 1000,
    boundary_conditions: dict[DomainFace, BoundaryCondition] | None = None,
    mesh_resolution_preset: MeshResolutionPreset = MeshResolutionPreset.MEDIUM,
    base_cell_size: float = 0.1,
    cell_counts: tuple[int, int, int] | None = None,
    surface_refinement_level: int = 2,
) -> ProjectConfig:
    values: dict[str, object] = {}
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
        domainMin=Point3D(x=-1, y=-1, z=-1),
        domainMax=Point3D(x=1, y=1, z=1),
        meshFile=mesh_file,
        flowRegime=flow_regime,
        kinematicViscosity=kinematic_viscosity,
        temperatureK=temperature_k,
        endTime=end_time,
        meshResolutionPreset=mesh_resolution_preset,
        baseCellSize=base_cell_size,
        surfaceRefinementLevel=surface_refinement_level,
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
        **values,
    )


class OpenFoamWriterTests(unittest.TestCase):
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
            self.assertIn("(rho|U|k|omega|epsilon|e|h)", fv_solution)
            self.assertIn("dimensions [pressure];", pressure)
            self.assertIn("internalField uniform 101325;", pressure)
            self.assertIn("value uniform 101325;", pressure)
            self.assertIn("internalField uniform 350;", temperature)
            self.assertIn("value uniform 350;", temperature)
            self.assertIn("minX\n    {\n        type fixedValue;", temperature)
            self.assertIn("maxX\n    {\n        type zeroGradient;", temperature)
            self.assertIn("minY\n    {\n        type zeroGradient;", temperature)
            self.assertIn("dimensions [dynamicDiffusivity];", thermal_diffusivity)
            self.assertIn("minX\n    {\n        type zeroGradient;", thermal_diffusivity)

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

    def test_mesh_quality_dictionary_is_written_with_snappy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            (case_dir / "constant" / "triSurface").mkdir(parents=True)
            (case_dir / "constant" / "triSurface" / "body.stl").write_text(
                "solid body\nendsolid body\n",
                encoding="utf-8",
            )

            generate_case(
                case_dir,
                make_config("body.stl", surface_refinement_level=4),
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
