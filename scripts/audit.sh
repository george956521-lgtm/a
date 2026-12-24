#!/usr/bin/env bash
# Repository audit entry point.

set +e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if command -v python3 >/dev/null 2>&1; then
  exec python3 "$SCRIPT_DIR/.audit_helper.py"
fi

if command -v python >/dev/null 2>&1; then
  if python -c 'import sys; sys.exit(0 if sys.version_info[0] >= 3 else 1)' >/dev/null 2>&1; then
    exec python "$SCRIPT_DIR/.audit_helper.py"
  fi
fi

if command -v node >/dev/null 2>&1; then
  exec node "$SCRIPT_DIR/.audit_helper.js"
fi

exec bash "$SCRIPT_DIR/.audit_fallback.sh"
