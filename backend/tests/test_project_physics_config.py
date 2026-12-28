from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.schemas import (
    BoundaryConditionType,
    DomainFace,
    ProjectConfig,
    ProjectCreateRequest,
    ProjectUpdateRequest,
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
            self.assertEqual(initial_config["endTime"], 1000)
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
            self.assertEqual(
                updated.boundary_conditions[DomainFace.MIN_X].type,
                BoundaryConditionType.PRESSURE_INLET,
            )
            self.assertEqual(saved_config["kinematicViscosity"], 1e-6)
            self.assertNotIn("fluidPreset", saved_config)
            self.assertEqual(saved_config["endTime"], 2500)
            self.assertEqual(
                saved_config["boundaryConditions"]["minX"]["pressure"],
                105000,
            )
            self.assertTrue(
                (case_dir / "constant" / "thermophysicalProperties").is_file()
            )
            self.assertIn("temperature", (case_dir / "0" / "T").read_text())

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
        self.assertEqual(config.end_time, 1000)
        self.assertEqual(config.mesh_resolution_preset.value, "custom")
        self.assertEqual(config.base_cell_size, 0.1)
        self.assertEqual((config.cells_x, config.cells_y, config.cells_z), (20, 20, 20))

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


if __name__ == "__main__":
    unittest.main()
