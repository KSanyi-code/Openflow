#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
START_SCRIPT="$ROOT_DIR/start.sh"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_FILE="$DESKTOP_DIR/openflow.desktop"

if [[ ! -x "$START_SCRIPT" ]]; then
  printf 'OpenFlow launcher is missing or not executable: %s\n' "$START_SCRIPT" >&2
  exit 1
fi

mkdir -p "$DESKTOP_DIR"
python3 - "$START_SCRIPT" "$DESKTOP_FILE" <<'PY'
import os
import sys
from pathlib import Path

start_script = Path(sys.argv[1]).resolve()
desktop_file = Path(sys.argv[2])
icon_file = start_script.parent / "frontend/public/openflow-logo.svg"

def quote_desktop_value(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

desktop_file.write_text(
    "\n".join(
        [
            "[Desktop Entry]",
            "Version=1.0",
            "Type=Application",
            "Name=OpenFlow",
            "Comment=Launch the OpenFlow CFD workspace",
            f"Exec={quote_desktop_value(str(start_script))}",
            f"Path={start_script.parent}",
            f"Icon={icon_file}",
            "Terminal=true",
            "Categories=Science;Engineering;",
            "",
        ]
    ),
    encoding="utf-8",
)
os.chmod(desktop_file, 0o644)
print(f"Installed desktop launcher: {desktop_file}")
PY
