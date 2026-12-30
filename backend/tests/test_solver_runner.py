from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.schemas import JobStatus, SolverStatus
from app.services.solver_runner import OpenFOAMLogParser, SolverRunner


FAKE_OPENFOAM_BASHRC = """\
blockMesh() { printf 'fake-blockMesh\\n'; }
surfaceFeatures() { printf 'fake-surfaceFeatures\\n'; }
snappyHexMesh() { printf 'fake-snappyHexMesh %s\\n' "$*"; }
decomposePar() { printf 'fake-decomposePar %s\\n' "$*"; }
mpirun() {
    printf 'fake-mpirun %s HWLOC=%s\\n' "$*" "$HWLOC_COMPONENTS"
    printf 'Time = 0.1\\nCourant Number mean: 0.1 max: 0.2\\nSolving for Ux, Initial residual = 1e-3\\n'
}
reconstructPar() { printf 'fake-reconstructPar\\n'; }
"""


class SolverRunnerTests(unittest.IsolatedAsyncioTestCase):
    def test_parser_extracts_time_courant_and_step_residuals(self) -> None:
        parser = OpenFOAMLogParser(target_end_time=0.5)

        initial = parser.parse_line("Time = 1.25e-1s")
        self.assertEqual(len(initial), 1)
        self.assertAlmostEqual(initial[0].time, 0.125)
        self.assertAlmostEqual(initial[0].progress_percent, 25.0)

        parser.parse_line("Courant Number mean: 2.5e-2 max: 8.0e-1")
        parser.parse_line("Solving for Ux, Initial residual = 1.0e-3")
        parser.parse_line("Solving for p, Initial residual = 4.2e-5")
        next_time = parser.parse_line("Time = 2.5e-1")

        completed_step = next_time[0]
        self.assertEqual(completed_step.time, 0.125)
        self.assertEqual(
            completed_step.residuals,
            {"Ux": 1.0e-3, "p": 4.2e-5},
        )
        self.assertEqual(completed_step.courant_mean, 2.5e-2)
        self.assertEqual(completed_step.courant_max, 8.0e-1)
        self.assertEqual(next_time[1].time, 0.25)
        self.assertEqual(next_time[1].residuals, {})

        final_step = parser.flush()
        self.assertIsNotNone(final_step)
        assert final_step is not None
        self.assertEqual(final_step.time, 0.25)
        self.assertEqual(final_step.progress_percent, 50.0)

    def test_parser_clamps_progress_after_target_time(self) -> None:
        parser = OpenFOAMLogParser(target_end_time=0.25)
        metrics = parser.parse_line("Time = 0.5")
        self.assertEqual(metrics[-1].progress_percent, 100.0)

    async def test_runs_mesh_steps_and_streams_combined_logs(self) -> None:
        await self._run_case(has_mesh=True)

    async def test_skips_mesh_steps_without_stl(self) -> None:
        await self._run_case(has_mesh=False)

    async def test_uses_compressible_solver_for_compressible_case(self) -> None:
        await self._run_case(has_mesh=False, solver_name="fluid")

    async def _run_case(
        self,
        has_mesh: bool,
        solver_name: str = "incompressibleFluid",
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            bashrc = temporary_path / "bashrc"
            bashrc.write_text(FAKE_OPENFOAM_BASHRC, encoding="utf-8")
            case_dir = temporary_path / "case"
            case_dir.mkdir()
            status_updates: list[SolverStatus] = []
            runner = SolverRunner(
                lambda _project_id, status: status_updates.append(status)
            )

            with patch("app.services.solver_runner.OPENFOAM_BASHRC", bashrc):
                job = runner.create_job(
                    "case",
                    case_dir,
                    has_mesh,
                    solver_name,
                )
                if job.task is None:
                    self.fail("Solver job was not scheduled.")
                await job.task
                stream = "".join(
                    [event async for event in runner.stream_events(job.job_id)]
                )

            self.assertEqual(job.status, JobStatus.COMPLETED)
            self.assertEqual(job.return_code, 0)
            self.assertEqual(
                status_updates,
                [SolverStatus.RUNNING, SolverStatus.COMPLETED],
            )
            self.assertIn("fake-blockMesh", stream)
            self.assertIn("event: metrics", stream)
            self.assertIn('"residuals":{"Ux":0.001}', stream)
            self.assertIn("fake-decomposePar -force", stream)
            self.assertNotIn("snappyHexMesh -overwrite", stream)
            self.assertIn(
                f"fake-mpirun --use-hwthread-cpus --oversubscribe "
                f"-np {os.cpu_count() or 1} "
                f"foamRun -solver {solver_name} -parallel HWLOC=-gl",
                stream,
            )
            self.assertIn("fake-reconstructPar", stream)
            if has_mesh:
                self.assertIn("fake-surfaceFeatures", stream)
                self.assertIn('"line":"fake-snappyHexMesh"', stream)
            else:
                self.assertNotIn("fake-surfaceFeatures", stream)
                self.assertNotIn("fake-snappyHexMesh", stream)


if __name__ == "__main__":
    unittest.main()
