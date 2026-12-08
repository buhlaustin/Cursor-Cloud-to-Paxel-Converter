#!/usr/bin/env bash
# Convert a Cloud Agent export, scan it, patch Paxel's upload.sh, and run it.
set -Eeuo pipefail

CONVERTER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=SCRIPTDIR/scripts/python-env.sh
source "$CONVERTER_DIR/scripts/python-env.sh"

usage() {
  cat <<'EOF'
Usage: paxel-upload-with-cloud-agents.sh /path/to/project [options] [-- paxel-args...]

Convert a Cursor Cloud Agent export to Paxel staging JSONL, scan for secrets,
patch a temporary copy of Paxel upload.sh, and run it from the project directory.

Options:
  --dry-run     Convert, scan, and patch, then stop before upload
  --yes         Continue when the secret scan reports redactions or raw patterns
  -h, --help    Show this help

Other arguments are passed to Paxel's upload.sh (for example --since 2m).

Environment:
  EXPORT_DIR                         Transcript export directory
  PAXEL_CLOUD_AGENT_CURSOR_DIR       Staging directory
  PAXEL_BRIDGE_ASSUME_REDACTED=1     Same as --yes for non-interactive runs
  YC_TOKEN                           Optional Paxel API token
EOF
}

if [[ $# -lt 1 ]]; then
  usage >&2
  exit 1
fi

if [[ "$1" == "-h" || "$1" == "--help" ]]; then
  usage
  exit 0
fi

PROJECT_DIR="$1"
shift

if [[ ! -d "$PROJECT_DIR" ]]; then
  echo "Project directory not found: $PROJECT_DIR" >&2
  exit 1
fi

DRY_RUN=0
ASSUME_YES=0
PASSTHROUGH=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --yes)
      ASSUME_YES=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      PASSTHROUGH+=("$@")
      break
      ;;
    *)
      PASSTHROUGH+=("$1")
      shift
      ;;
  esac
done

if [[ -n "${EXPORT_DIR:-}" ]]; then
  :
elif [[ -d "$PROJECT_DIR/cloud-agent-transcripts-export" ]]; then
  EXPORT_DIR="$PROJECT_DIR/cloud-agent-transcripts-export"
else
  EXPORT_DIR="$CONVERTER_DIR/cloud-agent-transcripts-export"
fi

OUTPUT_DIR="${PAXEL_CLOUD_AGENT_CURSOR_DIR:-$HOME/.paxel/cloud-agent-cursor-staging}"

echo "Converting Cursor Cloud Agent transcripts..."
echo "  export dir: $EXPORT_DIR"
echo "  workspace:  $PROJECT_DIR"
echo "  staging:    $OUTPUT_DIR"

run_python "$CONVERTER_DIR/convert-cloud-agent-transcripts-to-paxel.py" \
  --export-dir "$EXPORT_DIR" \
  --output-dir "$OUTPUT_DIR" \
  --workspace "$PROJECT_DIR"

set +e
run_python "$CONVERTER_DIR/redact.py" --scan "$OUTPUT_DIR"
scan_rc=$?
set -e
if [[ "$scan_rc" -ne 0 && "$scan_rc" -ne 3 ]]; then
  exit "$scan_rc"
fi

PIN_JSON="$CONVERTER_DIR/paxel-upstream.json"
pin_version="$(run_python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["version"])' "$PIN_JSON")"
pin_sha="$(run_python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["sha256"])' "$PIN_JSON")"
pin_url="$(run_python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["url"])' "$PIN_JSON")"

DOWNLOAD="$(mktemp "${TMPDIR:-/tmp}/paxel-upload-upstream.XXXXXX")"
PATCHED="$(mktemp "${TMPDIR:-/tmp}/paxel-upload-patched.XXXXXX.sh")"
cleanup() {
  rm -f "$DOWNLOAD" "$PATCHED"
}
trap cleanup EXIT

curl -fsSL "$pin_url" -o "$DOWNLOAD"
identity="$(run_python "$CONVERTER_DIR/patch-paxel-for-cloud-agents.py" --print-identity "$DOWNLOAD")"
actual_version="${identity%% *}"
actual_sha="${identity##* }"

if [[ "$actual_version" != "$pin_version" || "$actual_sha" != "$pin_sha" ]]; then
  echo "Warning: Paxel upload.sh does not match the pinned upstream." >&2
  echo "  pinned: ${pin_version} ${pin_sha}" >&2
  echo "  found:  ${actual_version} ${actual_sha}" >&2
  echo "The patches will still be attempted. If an anchor is missing, nothing will be uploaded." >&2
else
  echo "Paxel upload.sh ${actual_version} ${actual_sha} (matches pin)"
fi

cp "$DOWNLOAD" "$PATCHED"
run_python "$CONVERTER_DIR/patch-paxel-for-cloud-agents.py" "$PATCHED"
bash -n "$PATCHED"
echo "bash -n: ok"

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "Dry run complete. Patched upload.sh was not executed. Nothing was uploaded."
  exit 0
fi

if [[ "$scan_rc" -eq 3 ]]; then
  if [[ "$ASSUME_YES" -eq 1 || "${PAXEL_BRIDGE_ASSUME_REDACTED:-}" == "1" ]]; then
    echo "Continuing after the secret scan because confirmation was given."
  elif [[ -t 0 ]]; then
    echo "Redactions or secret patterns were found. Continue with upload? [y/N]"
    read -r reply
    case "$reply" in
      y|Y|yes|YES) ;;
      *)
        echo "Upload cancelled. Nothing was uploaded." >&2
        exit 1
        ;;
    esac
  else
    echo "Refusing to upload without confirmation. Re-run with --yes or PAXEL_BRIDGE_ASSUME_REDACTED=1." >&2
    echo "Nothing was uploaded." >&2
    exit 1
  fi
fi

export PAXEL_CLOUD_AGENT_CURSOR_DIR="$OUTPUT_DIR"

if [[ -z "${YC_TOKEN:-}" ]]; then
  echo "Warning: YC_TOKEN is not set. Paxel sign-in may still work via browser auth." >&2
fi

(
  cd "$PROJECT_DIR"
  if [[ ${#PASSTHROUGH[@]} -gt 0 ]]; then
    bash "$PATCHED" "${PASSTHROUGH[@]}"
  else
    bash "$PATCHED"
  fi
)
