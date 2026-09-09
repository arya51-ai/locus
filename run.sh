#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

APP_MODE=0
DEMO=0
ARGS=()
for arg in "$@"; do
  case "$arg" in
    --app) APP_MODE=1 ;;
    --demo) DEMO=1; ARGS+=("$arg") ;;
    *) ARGS+=("$arg") ;;
  esac
done

pick_python() {
  local candidate
  for candidate in \
    "$ROOT/.venv/bin/python" \
    /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 \
    /opt/homebrew/bin/python3.13 \
    /opt/homebrew/bin/python3.12 \
    /opt/homebrew/bin/python3 \
    /usr/local/bin/python3 \
    python3.13 python3.12 python3.11 python3.10 python3
  do
    if [ -x "$candidate" ] || command -v "$candidate" >/dev/null 2>&1; then
      local ver
      ver="$("$candidate" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)" || continue
      local major="${ver%%.*}"
      local minor="${ver#*.}"
      if [ "$major" -gt 3 ] || { [ "$major" -eq 3 ] && [ "$minor" -ge 10 ]; }; then
        echo "$candidate"
        return 0
      fi
    fi
  done
  echo "Locus needs Python 3.10 or newer." >&2
  exit 1
}

PYTHON="$(pick_python)"
VENV="$ROOT/.venv"
LOG_DIR="${HOME}/Library/Logs/Locus"
if ! mkdir -p "$LOG_DIR" 2>/dev/null; then
  LOG_DIR="$ROOT/data"
  mkdir -p "$LOG_DIR"
fi
LOG="$LOG_DIR/locus.log"

if [ ! -x "$VENV/bin/python" ]; then
  echo "First launch: creating a local virtualenv…"
  "$PYTHON" -m venv "$VENV"
fi

# shellcheck disable=SC1091
source "$VENV/bin/activate"

if ! python -c "import pymobiledevice3, webview" >/dev/null 2>&1; then
  echo "Installing Python packages (once)…"
  python -m pip install --upgrade pip >/dev/null
  python -m pip install -r "$ROOT/requirements.txt"
fi

# Already running from the Dock? Python --window reopens the native map.
export PYTHONUNBUFFERED=1
export PATH="/Library/Frameworks/Python.framework/Versions/3.13/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
cd "$ROOT"
if [ "$APP_MODE" -eq 1 ]; then
  exec python -m locus --window "${ARGS[@]}"
else
  exec python -m locus "${ARGS[@]}"
fi
