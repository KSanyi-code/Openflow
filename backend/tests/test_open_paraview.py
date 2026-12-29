from __future__ import annotations

import asyncio
import json
import os
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app import main


async def post_open_paraview(project_id: str) -> tuple[int, dict[str, object]]:
    messages: list[dict[str, object]] = []

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, object]) -> None:
        messages.append(message)

    await main.app(
        {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": f"/api/projects/{project_id}/open-paraview",
            "raw_path": f"/api/projects/{project_id}/open-paraview".encode(),
            "query_string": b"",
            "headers": [],
            "server": ("testserver", 80),
            "client": ("testclient", 1234),
        },
        receive,
        send,
    )
    response_start = next(
        message for message in messages if message["type"] == "http.response.start"
    )
    response_body = next(
        message for message in messages if message["type"] == "http.response.body"
    )
    return response_start["status"], json.loads(response_body["body"])


class OpenParaViewRouteTests(unittest.TestCase):
    def test_launches_case_with_graphical_environment(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            process = Mock(pid=4321)
            with (
                patch.object(main.project_manager, "get_case_dir", return_value=case_dir),
                patch.object(main.subprocess, "Popen", return_value=process) as popen,
                patch.dict(
                    os.environ,
                    {
                        "DISPLAY": ":1",
                        "WAYLAND_DISPLAY": "wayland-0",
                        "XDG_RUNTIME_DIR": "/run/user/1000",
                        "XAUTHORITY": "/tmp/xauthority",
                    },
                    clear=True,
                ),
            ):
                status_code, response = asyncio.run(post_open_paraview("1.4"))
                self.assertTrue((case_dir / "case.foam").is_file())

        self.assertEqual(status_code, 200)
        self.assertEqual(response["status"], "started")
        self.assertEqual(response["pid"], 4321)
        args, kwargs = popen.call_args
        self.assertEqual(
            args[0],
            [
                "bash",
                "-lc",
                f"paraview {shlex.quote(str(case_dir / 'case.foam'))}",
            ],
        )
        self.assertEqual(kwargs["env"]["DISPLAY"], ":1")
        self.assertEqual(kwargs["env"]["WAYLAND_DISPLAY"], "wayland-0")
        self.assertEqual(kwargs["env"]["XDG_RUNTIME_DIR"], "/run/user/1000")
        self.assertEqual(kwargs["env"]["XAUTHORITY"], "/tmp/xauthority")
        self.assertTrue(kwargs["start_new_session"])
        self.assertIs(kwargs["stdin"], main.subprocess.DEVNULL)
        self.assertIs(kwargs["stdout"], main.subprocess.DEVNULL)
        self.assertIs(kwargs["stderr"], main.subprocess.DEVNULL)

    def test_launch_error_returns_underlying_exception_message(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            case_dir = Path(temporary_directory)
            with (
                patch.object(main.project_manager, "get_case_dir", return_value=case_dir),
                patch.object(
                    main.subprocess,
                    "Popen",
                    side_effect=OSError("permission denied by desktop policy"),
                ),
            ):
                status_code, response = asyncio.run(post_open_paraview("1.4"))

        self.assertEqual(status_code, 503)
        self.assertIn(
            "permission denied by desktop policy",
            response["detail"],
        )


if __name__ == "__main__":
    unittest.main()
