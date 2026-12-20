#!/usr/bin/env bash
set -uo pipefail

PORT=8765

SOURCE="${BASH_SOURCE[0]}"
while [ -L "$SOURCE" ]; do
    DIR="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
    SOURCE="$(readlink "$SOURCE")"
    [[ "$SOURCE" != /* ]] && SOURCE="$DIR/$SOURCE"
done
ROOT_DIR="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
PID_FILE="${ROOT_DIR}/backend/data/server.pid"

stop_pid() {
    local pid="$1"
    [ -n "$pid" ] || return 0
    kill -0 "$pid" 2>/dev/null || return 0
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 20); do
        kill -0 "$pid" 2>/dev/null || return 0
        sleep 0.1
    done
    kill -9 "$pid" 2>/dev/null || true
}

if [ -f "$PID_FILE" ]; then
    PID="$(tr -d '[:space:]' < "$PID_FILE" 2>/dev/null || true)"
    stop_pid "$PID"
    rm -f "$PID_FILE"
fi

if command -v lsof >/dev/null 2>&1; then
    for pid in $(lsof -ti "tcp:${PORT}" -sTCP:LISTEN 2>/dev/null || true); do
        stop_pid "$pid"
    done
elif command -v fuser >/dev/null 2>&1; then
    fuser -k "${PORT}/tcp" >/dev/null 2>&1 || true
elif command -v pkill >/dev/null 2>&1; then
    pkill -f "uvicorn app.main:app.*--port ${PORT}" >/dev/null 2>&1 || true
fi

echo "Path of Assistant background server stopped."
