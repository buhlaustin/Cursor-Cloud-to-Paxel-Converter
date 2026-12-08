#!/usr/bin/env bash
# Source from the repo's bash entry points. Defines PYTHON and run_python.
# CONVERTER_DIR may already be set by the caller.
if [[ -z "${CONVERTER_DIR:-}" ]]; then
  CONVERTER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fi

RESOLVE_PY="$CONVERTER_DIR/scripts/resolve-python.sh"
if [[ ! -f "$RESOLVE_PY" ]]; then
  echo "Missing $RESOLVE_PY" >&2
  exit 1
fi

PYTHON="$("$RESOLVE_PY")"

run_python() {
  if [[ "$PYTHON" == *" "* ]]; then
    # shellcheck disable=SC2086
    $PYTHON "$@"
  else
    "$PYTHON" "$@"
  fi
}
