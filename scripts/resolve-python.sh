#!/usr/bin/env bash
# Pick a Python that actually runs (Windows Store "python3.exe" stubs fail -c import).
set -euo pipefail

_python_ok() {
  local -a cmd=("$@")
  "${cmd[@]}" -c "import sys" >/dev/null 2>&1
}

if [[ -n "${PYTHON:-}" ]]; then
  if [[ "$PYTHON" == *" "* ]]; then
  # shellcheck disable=SC2206
    parts=($PYTHON)
    _python_ok "${parts[@]}" && { printf '%s\n' "$PYTHON"; exit 0; }
  elif command -v "$PYTHON" >/dev/null 2>&1 && _python_ok "$PYTHON"; then
    printf '%s\n' "$PYTHON"
    exit 0
  fi
fi

if command -v python3 >/dev/null 2>&1 && _python_ok python3; then
  printf '%s\n' python3
  exit 0
fi

if command -v python >/dev/null 2>&1 && _python_ok python; then
  printf '%s\n' python
  exit 0
fi

if command -v py >/dev/null 2>&1 && _python_ok py -3; then
  printf '%s\n' "py -3"
  exit 0
fi

if command -v py >/dev/null 2>&1 && _python_ok py; then
  printf '%s\n' py
  exit 0
fi

echo "No working Python found." >&2
echo "On Windows Git Bash: install Python from https://www.python.org/downloads/ (check \"Add to PATH\")," >&2
echo "or use the Python launcher (py -3), and disable App execution aliases for python.exe / python3.exe" >&2
echo "  Settings → Apps → Advanced app settings → App execution aliases" >&2
exit 1