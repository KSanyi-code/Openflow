#!/usr/bin/env bash
set -Eeuo pipefail

export HWLOC_COMPONENTS=-gl
[ -f "$HOME/.bashrc" ] && source "$HOME/.bashrc" || true

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_PYTHON="$ROOT_DIR/backend/.venv/bin/python"
FRONTEND_VITE="$ROOT_DIR/frontend/node_modules/.bin/vite"
BACKEND_PID=""
FRONTEND_PID=""

if [[ ! -x "$BACKEND_PYTHON" ]]; then
  printf 'Backend virtual environment not found. Create it and install backend/requirements.txt first.\n' >&2
  exit 1
fi

if [[ ! -x "$FRONTEND_VITE" ]]; then
  printf 'Frontend dependencies not found. Run npm install in frontend/ first.\n' >&2
  exit 1
fi

cleanup() {
  local exit_status=$?
  trap - EXIT INT TERM

  for pid in "$BACKEND_PID" "$FRONTEND_PID"; do
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill -TERM "$pid" 2>/dev/null || true
    fi
  done

  for pid in "$BACKEND_PID" "$FRONTEND_PID"; do
    if [[ -n "$pid" ]]; then
      wait "$pid" 2>/dev/null || true
    fi
  done

  exit "$exit_status"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

(
  cd "$ROOT_DIR/backend"
  exec "$BACKEND_PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
) &
BACKEND_PID=$!

(
  cd "$ROOT_DIR/frontend"
  exec "$FRONTEND_VITE" --host 127.0.0.1 --port 5173
) &
FRONTEND_PID=$!

wait_for_url() {
  local label="$1"
  local url="$2"
  local pid="$3"
  local attempt

  for attempt in {1..60}; do
    if curl --fail --silent --show-error --max-time 2 "$url" >/dev/null 2>&1; then
      printf '%s is ready at %s\n' "$label" "$url"
      return 0
    fi
    if ! kill -0 "$pid" 2>/dev/null; then
      printf '%s exited before becoming ready.\n' "$label" >&2
      return 1
    fi
    sleep 0.5
  done

  printf '%s did not become ready at %s.\n' "$label" "$url" >&2
  return 1
}

wait_for_url "FastAPI backend" "http://127.0.0.1:8000/health" "$BACKEND_PID"
wait_for_url "Vite frontend" "http://127.0.0.1:5173/" "$FRONTEND_PID"

xdg-open "http://localhost:5173" || printf 'Could not open a browser; visit http://localhost:5173\n' >&2
printf 'OpenFlow is running. Press Ctrl+C to stop both services.\n'

while kill -0 "$BACKEND_PID" 2>/dev/null && kill -0 "$FRONTEND_PID" 2>/dev/null; do
  sleep 1
done

printf 'An OpenFlow service exited; stopping the remaining service.\n' >&2
exit 1

