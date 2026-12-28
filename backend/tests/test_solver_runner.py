from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.schemas import JobStatus, SolverStatus
from app.services.solver_runner import SolverRunner


FAKE_OPENFOAM_BASHRC = """\
blockMesh() { printf 'fake-blockMesh\\n'; }
surfaceFeatures() { printf 'fake-surfaceFeatures\\n'; }
snappyHexMesh() { printf 'fake-snappyHexMesh %s\\n' "$*"; }
decomposePar() { printf 'fake-decomposePar %s\\n' "$*"; }
mpirun() { printf 'fake-mpirun %s HWLOC=%s\\n' "$*" "$HWLOC_COMPONENTS"; }
reconstructPar() { printf 'fake-reconstructPar\\n'; }
"""


class SolverRunnerTests(unittest.IsolatedAsyncioTestCase):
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
