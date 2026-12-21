#!/usr/bin/env bash
set -uo pipefail

PORT=8765
URL="http://127.0.0.1:${PORT}"
HEALTH_URL="${URL}/api/health"
NO_BROWSER=0

for arg in "$@"; do
    case "$arg" in
        --no-browser) NO_BROWSER=1 ;;
    esac
done

# Resolve symlinks (e.g. ~/.local/bin/path-of-assistant -> $INSTALL_DIR/launch_app.sh)
SOURCE="${BASH_SOURCE[0]}"
while [ -L "$SOURCE" ]; do
    DIR="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
    SOURCE="$(readlink "$SOURCE")"
    [[ "$SOURCE" != /* ]] && SOURCE="$DIR/$SOURCE"
done
ROOT_DIR="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
BACKEND_DIR="${ROOT_DIR}/backend"
DATA_DIR="${BACKEND_DIR}/data"
PYTHON_BIN="${BACKEND_DIR}/.venv/bin/python"
PID_FILE="${DATA_DIR}/server.pid"
LOG_FILE="${DATA_DIR}/server.log"
UPDATE_FLAG="${DATA_DIR}/update_pending.txt"

mkdir -p "$DATA_DIR"

# GUI desktop launchers often omit ~/.local/bin and Homebrew from PATH; include common CLI paths.
for extra in "$HOME/.local/bin" "$HOME/.antigravity/bin" "$HOME/.opencode/bin" "$HOME/.cargo/bin" "/opt/homebrew/bin" "/opt/homebrew/sbin" "/usr/local/bin"; do
    if [ -d "$extra" ] && [[ ":$PATH:" != *":$extra:"* ]]; then
        PATH="${extra}:${PATH}"
    fi
done
export PATH

if [ ! -x "$PYTHON_BIN" ]; then
    echo "Path of Assistant environment not found at ${PYTHON_BIN}." >&2
    echo "Run ${ROOT_DIR}/installer/setup.sh first." >&2
    exit 1
fi

is_server_ready() {
    if command -v curl >/dev/null 2>&1; then
        curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1
    else
        "$PYTHON_BIN" -c "import urllib.request; urllib.request.urlopen('${HEALTH_URL}', timeout=2)" >/dev/null 2>&1
    fi
}

# Give the server a moment to finish sending the restart response before stopping it.
if [ "$NO_BROWSER" -eq 1 ]; then
    sleep 0.8
fi

# Handle pending in-app update: restart server and install updated requirements if flagged.
if [ -f "$UPDATE_FLAG" ]; then
    if is_server_ready; then
        "${ROOT_DIR}/stop_app.sh" >/dev/null 2>&1 || true
        for _ in $(seq 1 25); do
            is_server_ready || break
            sleep 0.2
        done
    fi
    FLAG_CONTENT="$(tr -d '[:space:]' < "$UPDATE_FLAG" 2>/dev/null || true)"
    if [ "$FLAG_CONTENT" = "pip" ]; then
        if "$PYTHON_BIN" -m pip install -r "${BACKEND_DIR}/requirements.txt" >>"$LOG_FILE" 2>&1; then
            rm -f "$UPDATE_FLAG"
        fi
    else
        rm -f "$UPDATE_FLAG"
    fi
fi

if ! is_server_ready; then
    (
        cd "$BACKEND_DIR"
        nohup "$PYTHON_BIN" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" \
            >>"$LOG_FILE" 2>&1 </dev/null &
        echo $! > "$PID_FILE"
    )

    for _ in $(seq 1 30); do
        sleep 0.4
        if is_server_ready; then
            break
        fi
    done
fi

if [ "$NO_BROWSER" -eq 1 ]; then
    exit 0
fi

# Respect "Open in standalone window" from backend/data/app_settings.json (default true)
OPEN_IN_APP_WINDOW="true"
SETTINGS_FILE="${DATA_DIR}/app_settings.json"
if [ -f "$SETTINGS_FILE" ]; then
    OPEN_IN_APP_WINDOW="$("$PYTHON_BIN" -c '
import json, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
    print("false" if data.get("open_in_app_window") is False else "true")
except Exception:
    print("true")
' "$SETTINGS_FILE" 2>/dev/null || echo "true")"
fi

if [ "$OPEN_IN_APP_WINDOW" = "true" ]; then
    if [ "$(uname -s)" = "Darwin" ]; then
        for app_bin in \
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser" \
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge" \
            "/Applications/Chromium.app/Contents/MacOS/Chromium" \
            "/Applications/Vivaldi.app/Contents/MacOS/Vivaldi"; do
            if [ -x "$app_bin" ]; then
                nohup "$app_bin" "--app=${URL}" "--window-size=1180,820" >/dev/null 2>&1 </dev/null &
                exit 0
            fi
        done
    else
        for candidate in \
            google-chrome google-chrome-stable \
            chromium chromium-browser \
            brave-browser brave \
            microsoft-edge microsoft-edge-stable \
            vivaldi vivaldi-stable; do
            if command -v "$candidate" >/dev/null 2>&1; then
                nohup "$candidate" "--app=${URL}" "--window-size=1180,820" >/dev/null 2>&1 </dev/null &
                exit 0
            fi
        done
    fi
fi

if command -v xdg-open >/dev/null 2>&1; then
    nohup xdg-open "$URL" >/dev/null 2>&1 </dev/null &
elif command -v open >/dev/null 2>&1; then
    open "$URL"
else
    echo "Path of Assistant is running at ${URL}"
fi
