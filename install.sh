#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="${PYTHON:-python3}"
BACKEND_VENV="$ROOT_DIR/backend/.venv"
BACKEND_PYTHON="$BACKEND_VENV/bin/python"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  printf 'Python interpreter not found: %s\n' "$PYTHON_BIN" >&2
  exit 1
fi

if ! command -v npm >/dev/null 2>&1; then
  printf 'npm was not found. Install a supported Node.js release and npm first.\n' >&2
  exit 1
fi

"$PYTHON_BIN" -m venv "$BACKEND_VENV"
"$BACKEND_PYTHON" -m pip install --upgrade pip
"$BACKEND_PYTHON" -m pip install -r "$ROOT_DIR/backend/requirements.txt"

(
  cd "$ROOT_DIR/frontend"
  npm install
)

printf 'OpenFlow dependencies installed.\n'
