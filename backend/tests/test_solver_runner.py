from __future__ import annotations

import os
import tempfile
import struct
import unittest
from pathlib import Path
from unittest.mock import patch

from app.schemas import JobStatus, SolverStatus
from app.services.solver_runner import SolverLogParser, SolverRunner


FAKE_OPENFOAM_BASHRC = """\
blockMesh() { printf 'fake-blockMesh\\n'; }
surfaceFeatures() { printf 'fake-surfaceFeatures\\n'; }
snappyHexMesh() { printf 'fake-snappyHexMesh %s\\n' "$*"; }
decomposePar() { printf 'fake-decomposePar %s\\n' "$*"; }
mpirun() {
    printf 'fake-mpirun %s HWLOC=%s\\n' "$*" "$HWLOC_COMPONENTS"
    while [ "$#" -gt 0 ] && [ "$1" != "foamRun" ]; do shift; done
    if [ "$#" -gt 0 ]; then "$@"; fi
}
foamRun() {
    printf 'Time = 0\\n'
    printf 'Courant Number mean: 0.02 max: 0.12\\n'
    printf 'Solving for Ux, Initial residual = 0.25, Final residual = 0.01, No Iterations 2\\n'
    printf 'Solving for p, Initial residual = 0.8, Final residual = 0.02, No Iterations 3\\n'
    printf 'Time = 0.1\\n'
    printf 'Solving for omega, Initial residual = 0.004, Final residual = 0.001, No Iterations 1\\n'
}
reconstructPar() { printf 'fake-reconstructPar\\n'; }
"""


class SolverRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_runs_mesh_steps_and_streams_combined_logs(self) -> None:
        await self._run_case(has_mesh=True)

    async def test_skips_mesh_steps_without_stl(self) -> None:
        await self._run_case(has_mesh=False)

    async def test_uses_compressible_solver_for_compressible_case(self) -> None:
        await self._run_case(has_mesh=False, solver_name="fluid")

    async def test_removes_stale_time_and_processor_directories_before_run(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            bashrc = temporary_path / "bashrc"
            bashrc.write_text(FAKE_OPENFOAM_BASHRC, encoding="utf-8")
            case_dir = temporary_path / "case"
            case_dir.mkdir()
            for name in ("0", "1", "2.5", "processor0", "processor12", "constant", "system"):
                (case_dir / name).mkdir()
            runner = SolverRunner(lambda _project_id, _status: None)

            with patch("app.services.solver_runner.OPENFOAM_BASHRC", bashrc):
                job = runner.create_job("case", case_dir, False)
                self.assertTrue((case_dir / "0").is_dir())
                self.assertTrue((case_dir / "constant").is_dir())
                self.assertTrue((case_dir / "system").is_dir())
                self.assertFalse((case_dir / "1").exists())
                self.assertFalse((case_dir / "2.5").exists())
                self.assertFalse((case_dir / "processor0").exists())
                self.assertFalse((case_dir / "processor12").exists())
                if job.task is None:
                    self.fail("Solver job was not scheduled.")
                await job.task

            self.assertEqual(job.status, JobStatus.COMPLETED)

    def test_parses_latest_aero_coefficients_and_newton_forces(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            post_processing = case_dir / "postProcessing" / "forceCoeffs1" / "10"
            post_processing.mkdir(parents=True)
            (post_processing / "coefficient.dat").write_text(
                "# Time CmPitch Cd Cl Cs\n"
                "1 0.1 0.8 -0.25 0.12\n"
                "2 0.2 0.9 -0.30 0.15\n",
                encoding="utf-8",
            )
            tri_surface = case_dir / "constant" / "triSurface"
            tri_surface.mkdir(parents=True)
            mesh_path = tri_surface / "body.stl"
            mesh_path.write_bytes(
                b"\0" * 80
                + struct.pack("<I", 1)
                + struct.pack(
                    "<12fH",
                    0, 0, 1,
                    -1, -1, 0,
                    1, -1, 0,
                    0, 1, 0,
                    0,
                )
            )

            runner = SolverRunner(lambda _project_id, _status: None)
            aero = runner._read_latest_aero_forces(
                case_dir,
                inlet_velocity=20,
                reference_area_override=2.0,
                reference_length_override=1.0,
            )

        self.assertIsNotNone(aero)
        assert aero is not None
        self.assertAlmostEqual(aero.cd, 0.9)
        self.assertAlmostEqual(aero.cl, -0.30)
        self.assertAlmostEqual(aero.cs, 0.15)
        expected = 0.5 * 1.225 * 20**2 * 2.0
        self.assertAlmostEqual(aero.drag_n, expected * 0.9)
        self.assertAlmostEqual(aero.lift_n, expected * -0.30)

    def test_log_parser_collects_time_courant_and_initial_residuals_per_step(self) -> None:
        parser = SolverLogParser()
        self.assertIsNone(parser.feed("Time = 0"))
        parser.feed("Courant Number mean: 0.025 max: 1.2e-1")
        parser.feed("Solving for Ux, Initial residual = 2.5e-2, Final residual = 0")
        parser.feed("Solving for p, Initial residual = 7.0e-1, Final residual = 0")
        first_step = parser.feed("Time = 1.25e-2s")
        parser.feed("Solving for omega, Initial residual = 4.0e-4, Final residual = 0")
        second_step = parser.flush()

        self.assertEqual(
            first_step,
            {
                "time": 0.0,
                "residuals": {"Ux": 0.025, "p": 0.7},
                "courantMean": 0.025,
                "courantMax": 0.12,
            },
        )
        self.assertEqual(
            second_step,
            {"time": 0.0125, "residuals": {"omega": 0.0004}},
        )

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
                (case_dir / "0").mkdir()
                (case_dir / "1").mkdir()
                (case_dir / "processor0").mkdir()
                (case_dir / "constant").mkdir()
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
            self.assertIn("fake-decomposePar -force", stream)
            self.assertNotIn("snappyHexMesh -overwrite", stream)
            self.assertIn(
                f"fake-mpirun --use-hwthread-cpus --oversubscribe "
                f"-np {os.cpu_count() or 1} "
                f"foamRun -solver {solver_name} -parallel HWLOC=-gl",
                stream,
            )
            self.assertIn("fake-reconstructPar", stream)
            self.assertIn("event: metrics", stream)
            self.assertIn('"courantMax":0.12', stream)
            self.assertIn('"Ux":0.25', stream)
            self.assertIn('"omega":0.004', stream)
            if has_mesh:
                self.assertIn("fake-surfaceFeatures", stream)
                self.assertIn('"line":"fake-snappyHexMesh"', stream)
            else:
                self.assertNotIn("fake-surfaceFeatures", stream)
                self.assertNotIn("fake-snappyHexMesh", stream)


if __name__ == "__main__":
    unittest.main()
