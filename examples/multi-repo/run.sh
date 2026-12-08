#!/usr/bin/env bash
# Upload every repo named in a JSON config. See repos.example.json.
set -euo pipefail

CONVERTER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=SCRIPTDIR/../../scripts/python-env.sh
source "$CONVERTER_DIR/scripts/python-env.sh"

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 /path/to/repos.json [--dry-run]" >&2
  echo "Copy examples/multi-repo/repos.example.json and replace the placeholders." >&2
  exit 1
fi

run_python "$CONVERTER_DIR/examples/multi-repo/run.py" "$@"
