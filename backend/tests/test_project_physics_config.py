from __future__ import annotations

import io
import json
import struct
import tempfile
import unittest
from pathlib import Path

from app.schemas import (
    BoundaryConditionType,
    DomainFace,
    ModelTransform,
    Point3D,
    ProjectConfig,
    ProjectCreateRequest,
    ProjectUpdateRequest,
    Scale3D,
)
from app.services.project_manager import ProjectManager


class ProjectPhysicsConfigTests(unittest.TestCase):
    def test_physics_settings_persist_and_regenerate_case(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            manager = ProjectManager(Path(temporary_directory))
            project = manager.create_project(
                ProjectCreateRequest(name="physics-case")
            )
            case_dir = Path(project.path)
            initial_config = json.loads(
                (case_dir / "case_config.json").read_text(encoding="utf-8")
            )

            self.assertEqual(initial_config["kinematicViscosity"], 1.5e-5)
            self.assertEqual(initial_config["flowRegime"], "incompressible")
            self.assertEqual(initial_config["temperatureK"], 300.0)
            self.assertEqual(initial_config["iterations"], 100)
            self.assertEqual(initial_config["endTime"], 100)
            self.assertEqual(initial_config["timeMode"], "steady")
            self.assertEqual(initial_config["flowRegime"], "incompressible")
            self.assertEqual(initial_config["transientEndTime"], 1.0)
            self.assertEqual(initial_config["deltaT"], 0.001)
            self.assertEqual(initial_config["maxCourant"], 0.8)
            self.assertEqual(initial_config["writeIntervalSeconds"], 0.1)
            self.assertEqual(initial_config["domainCenter"], {"x": 0, "y": 0, "z": 0})
            self.assertEqual(initial_config["meshResolutionPreset"], "medium")
            self.assertEqual(initial_config["baseCellSize"], 0.1)
            self.assertEqual(
                (initial_config["cellsX"], initial_config["cellsY"], initial_config["cellsZ"]),
                (120, 40, 40),
            )
            self.assertEqual(initial_config["surfaceRefinementLevel"], 2)
            self.assertEqual(
                initial_config["boundaryConditions"]["minX"]["type"],
                "velocity_inlet",
            )
            self.assertEqual(
                initial_config["boundaryConditions"]["maxX"]["type"],
                "outlet",
            )

            updated = manager.update_project(
                project.id,
                ProjectUpdateRequest.model_validate(
                    {
                        "kinematicViscosity": 1e-6,
                        "flowRegime": "compressible",
                        "temperatureK": 325,
                        "endTime": 2500,
                        "timeMode": "transient",
                        "deltaT": 0.002,
                        "maxCourant": 0.6,
                        "transientEndTime": 2.5,
                        "writeIntervalSeconds": 0.05,
                        "writeInterval": 25,
                        "boundaryConditions": {
                            "minX": {
                                "type": "pressure_inlet",
                                "pressure": 105000,
                            }
                        },
                    }
                ),
            )
            saved_config = json.loads(
                (case_dir / "case_config.json").read_text(encoding="utf-8")
            )

            self.assertEqual(updated.kinematic_viscosity, 1e-6)
            self.assertEqual(updated.flow_regime.value, "compressible")
            self.assertEqual(updated.temperature_k, 325)
            self.assertEqual(updated.end_time, 2500)
            self.assertEqual(updated.iterations, 2500)
            self.assertEqual(updated.time_mode.value, "transient")
            self.assertEqual(updated.delta_t, 0.002)
            self.assertEqual(updated.max_courant, 0.6)
            self.assertEqual(updated.transient_end_time, 2.5)
            self.assertEqual(updated.write_interval_seconds, 0.05)
            self.assertEqual(
                updated.boundary_conditions[DomainFace.MIN_X].type,
                BoundaryConditionType.PRESSURE_INLET,
            )
            self.assertEqual(saved_config["kinematicViscosity"], 1e-6)
            self.assertNotIn("fluidPreset", saved_config)
            self.assertEqual(saved_config["endTime"], 2500)
            self.assertEqual(saved_config["iterations"], 2500)
            self.assertEqual(saved_config["timeMode"], "transient")
            self.assertEqual(saved_config["writeInterval"], 25)
            self.assertEqual(
                saved_config["boundaryConditions"]["minX"]["pressure"],
                105000,
            )
            self.assertTrue(
                (case_dir / "constant" / "thermophysicalProperties").is_file()
            )
            self.assertIn("temperature", (case_dir / "0" / "T").read_text())

    def test_switching_back_to_incompressible_removes_compressible_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            manager = ProjectManager(Path(temporary_directory))
            project = manager.create_project(
                ProjectCreateRequest(name="regime-switch-case")
            )
            case_dir = Path(project.path)
            manager.update_project(
                project.id,
                ProjectUpdateRequest(flowRegime="compressible"),
            )
            self.assertTrue((case_dir / "system" / "fvConstraints").is_file())
            self.assertTrue((case_dir / "constant" / "fvConstraints").is_file())
            self.assertTrue((case_dir / "0" / "T").is_file())
            self.assertTrue((case_dir / "0" / "alphat").is_file())

            manager.update_project(
                project.id,
                ProjectUpdateRequest(flowRegime="incompressible"),
            )

        self.assertFalse((case_dir / "system" / "fvConstraints").exists())
        self.assertFalse((case_dir / "constant" / "fvConstraints").exists())
        self.assertFalse((case_dir / "0" / "T").exists())
        self.assertFalse((case_dir / "0" / "alphat").exists())
        self.assertFalse((case_dir / "constant" / "thermophysicalProperties").exists())

    def test_legacy_case_config_migrates_old_boundary_strings(self) -> None:
        config = ProjectConfig.model_validate(
            {
                "id": "legacy-case",
                "name": "Legacy case",
                "createdAt": "2026-12-28T00:00:00Z",
                "updatedAt": "2026-12-28T00:00:00Z",
                "fluidPreset": "water",
                "cellsPerUnit": 10,
                "kinematicViscosity": 1e-6,
                "domainMin": {"x": -1, "y": -1, "z": -1},
                "domainMax": {"x": 1, "y": 1, "z": 1},
                "boundaryConditions": {
                    "minX": "Inlet",
                    "maxX": "Outlet",
                    "minY": "Wall",
                    "maxY": "Symmetry",
                },
            }
        )

        self.assertEqual(
            config.boundary_conditions[DomainFace.MIN_X].type,
            BoundaryConditionType.VELOCITY_INLET,
        )
        self.assertEqual(
            config.boundary_conditions[DomainFace.MAX_Y].type,
            BoundaryConditionType.SYMMETRY,
        )
        self.assertEqual(config.kinematic_viscosity, 1e-6)
        self.assertEqual(config.end_time, 100)
        self.assertEqual(config.mesh_resolution_preset.value, "custom")
        self.assertEqual(config.base_cell_size, 0.1)
        self.assertEqual((config.cells_x, config.cells_y, config.cells_z), (20, 20, 20))

    def test_legacy_config_derives_center_from_shifted_domain_bounds(self) -> None:
        config = ProjectConfig.model_validate(
            {
                "id": "shifted-legacy",
                "name": "Shifted legacy case",
                "createdAt": "2026-12-28T00:00:00Z",
                "updatedAt": "2026-12-28T00:00:00Z",
                "domainMin": {"x": 4, "y": -3, "z": 10},
                "domainMax": {"x": 8, "y": 5, "z": 14},
            }
        )

        self.assertEqual(
            config.domain_center.model_dump(),
            {"x": 6, "y": 1, "z": 12},
        )
        self.assertEqual(
            config.domain_min.model_dump(),
            {"x": 4, "y": -3, "z": 10},
        )
        self.assertEqual(
            config.domain_max.model_dump(),
            {"x": 8, "y": 5, "z": 14},
        )

    def test_legacy_end_time_migrates_to_iterations(self) -> None:
        config = ProjectConfig.model_validate(
            {
                "id": "legacy-time",
                "name": "Legacy time",
                "createdAt": "2026-12-28T00:00:00Z",
                "updatedAt": "2026-12-28T00:00:00Z",
                "domainMin": {"x": -1, "y": -1, "z": -1},
                "domainMax": {"x": 1, "y": 1, "z": 1},
                "endTime": 750,
            }
        )

        self.assertEqual(config.iterations, 750)
        self.assertEqual(config.write_interval, 75)
        self.assertEqual(config.time_mode.value, "steady")
        self.assertEqual(config.flow_regime.value, "incompressible")

    def test_resolution_preset_recalculates_when_domain_changes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            manager = ProjectManager(Path(temporary_directory))
            project = manager.create_project(
                ProjectCreateRequest(name="resolution-case")
            )

            updated = manager.update_project(
                project.id,
                ProjectUpdateRequest.model_validate(
                    {"domain": {"x": 6, "y": 3, "z": 2}}
                ),
            )

            self.assertEqual(
                (updated.cells_x, updated.cells_y, updated.cells_z),
                (60, 30, 20),
            )

            fine = manager.update_project(
                project.id,
                ProjectUpdateRequest.model_validate(
                    {"meshResolutionPreset": "fine"}
                ),
            )
            self.assertEqual(fine.base_cell_size, 0.05)
            self.assertEqual((fine.cells_x, fine.cells_y, fine.cells_z), (120, 60, 40))

            custom = manager.update_project(
                project.id,
                ProjectUpdateRequest.model_validate(
                    {
                        "cellsX": 23,
                        "cellsY": 11,
                        "cellsZ": 5,
                    }
                ),
            )
            self.assertEqual(custom.mesh_resolution_preset.value, "custom")
            self.assertEqual(
                (custom.cells_x, custom.cells_y, custom.cells_z),
                (23, 11, 5),
            )

    def test_domain_center_and_size_persist_as_shifted_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            manager = ProjectManager(Path(temporary_directory))
            project = manager.create_project(
                ProjectCreateRequest(name="centered-case")
            )
            updated = manager.update_project(
                project.id,
                ProjectUpdateRequest.model_validate(
                    {
                        "domain": {"x": 6, "y": 3, "z": 2},
                        "domainCenter": {"x": 4, "y": -2, "z": 5},
                    }
                ),
            )
            saved = json.loads(
                (Path(project.path) / "case_config.json").read_text(encoding="utf-8")
            )

        self.assertEqual(updated.domain_center.x, 4)
        self.assertEqual(updated.domain_center.y, -2)
        self.assertEqual(updated.domain_center.z, 5)
        self.assertEqual(updated.domain_min.model_dump(), {"x": 1, "y": -3.5, "z": 4})
        self.assertEqual(updated.domain_max.model_dump(), {"x": 7, "y": -0.5, "z": 6})
        self.assertEqual(saved["domainCenter"], {"x": 4, "y": -2, "z": 5})

    def test_transform_is_persisted_and_upload_is_preserved_as_raw_stl(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            manager = ProjectManager(Path(temporary_directory))
            project = manager.create_project(
                ProjectCreateRequest(name="transformed-case")
            )
            manager.update_project(
                project.id,
                ProjectUpdateRequest(
                    modelTransform=ModelTransform(
                        position=Point3D(x=3, y=4, z=5),
                        rotation=Point3D(x=0, y=0, z=90),
                        scale=Scale3D(x=2, y=2, z=2),
                    )
                ),
            )
            raw_stl = (
                b"Triangle fixture".ljust(80, b"\0")
                + struct.pack("<I", 1)
                + struct.pack(
                    "<12fH",
                    0,
                    0,
                    1,
                    0,
                    0,
                    0,
                    1,
                    0,
                    0,
                    0,
                    1,
                    0,
                    0,
                )
            )
            uploaded = manager.save_geometry(
                project.id,
                "triangle.stl",
                io.BytesIO(raw_stl),
            )
            case_dir = Path(project.path)
            raw_path = case_dir / "constant" / "triSurface" / "raw_triangle.stl"
            baked_path = case_dir / "constant" / "triSurface" / "triangle.stl"
            response_mesh_path = manager.get_geometry_path(
                project.id,
                "triangle.stl",
            )
            saved_config = json.loads(
                (case_dir / "case_config.json").read_text(encoding="utf-8")
            )
            surface_features = (
                case_dir / "system" / "surfaceFeaturesDict"
            ).read_text()
            snappy_dict = (
                case_dir / "system" / "snappyHexMeshDict"
            ).read_text()
            baked_bytes = baked_path.read_bytes()

            self.assertEqual(uploaded.model_transform.scale.x, 2)
            self.assertEqual(raw_path.read_bytes(), raw_stl)
            self.assertNotEqual(baked_bytes, raw_stl)
            self.assertEqual(response_mesh_path, raw_path)
            self.assertEqual(saved_config["modelTransform"]["position"]["x"], 3)
            self.assertIn('"triangle.stl"', surface_features)
            self.assertIn('file "triangle.stl";', snappy_dict)
            baked_path.write_bytes(b"stale transformed data")
            manager.prepare_case(project.id)
            self.assertEqual(baked_path.read_bytes(), baked_bytes)


if __name__ == "__main__":
    unittest.main()
