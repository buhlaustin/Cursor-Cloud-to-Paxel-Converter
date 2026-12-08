#!/usr/bin/env python3
"""Patch Paxel upload.sh in place to support Cursor Cloud Agent JSONL staging."""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

PATCHES: list[tuple[str, str, str]] = [
    (
        "collect_cursor_sessions cloud staging import",
        """collect_cursor_sessions() {
  local tmpdir="$1"
  local selected_remote="${2:-}"

  # Dependency check. jq gates BOTH sources; sqlite3 gates only the legacy
  # state.vscdb path — the ~/.cursor/projects transcripts are plain JSONL, so
  # a host without sqlite3 (Windows Git Bash) can still read those.
  if ! command -v jq &>/dev/null; then""",
        """collect_cursor_sessions() {
  local tmpdir="$1"
  local selected_remote="${2:-}"

  # Cloud Agent staging import (Cursor Cloud → Paxel bridge)
  if [ -n "${PAXEL_CLOUD_AGENT_CURSOR_DIR:-}" ] && [ -d "$PAXEL_CLOUD_AGENT_CURSOR_DIR" ]; then
    local cloud_count=0
    for bucket in "$PAXEL_CLOUD_AGENT_CURSOR_DIR"/_cursor_*/; do
      [ -d "$bucket" ] || continue
      local bucket_name
      bucket_name=$(basename "$bucket")
      mkdir -p "$tmpdir/$bucket_name"
      cp -f "$bucket"/*.jsonl "$tmpdir/$bucket_name/" 2>/dev/null || true
      cloud_count=$((cloud_count + $(find "$tmpdir/$bucket_name" -name "*.jsonl" 2>/dev/null | wc -l | tr -d ' ')))
    done
    if [ -f "$PAXEL_CLOUD_AGENT_CURSOR_DIR/_metadata.json" ]; then
      cp -f "$PAXEL_CLOUD_AGENT_CURSOR_DIR/_metadata.json" "$tmpdir/_metadata.json"
    fi
    if [ "$cloud_count" -gt 0 ]; then
      echo "  Cursor Cloud Agent: ${cloud_count} sessions imported from staging" >&2
      return 0
    fi
  fi

  # Dependency check. jq gates BOTH sources; sqlite3 gates only the legacy
  # state.vscdb path — the ~/.cursor/projects transcripts are plain JSONL, so
  # a host without sqlite3 (Windows Git Bash) can still read those.
  if ! command -v jq &>/dev/null; then""",
    ),
    (
        "session_count includes cloud staging imports (project picker)",
        """local session_count=$((claude_count + codex_main_count))
  # If no Claude/Codex sessions, fold in opencode/Gemini (same helpers + condition as""",
        """local cursor_import_count=0
  if [ -n "${PAXEL_CLOUD_AGENT_CURSOR_DIR:-}" ] && [ -d "$PAXEL_CLOUD_AGENT_CURSOR_DIR" ]; then
    cursor_import_count=$(find "$PAXEL_CLOUD_AGENT_CURSOR_DIR" -maxdepth 2 -path "*/_cursor_*/*.jsonl" 2>/dev/null | wc -l | tr -d ' ')
  fi
  local session_count=$((claude_count + codex_main_count + cursor_import_count))
  # If no Claude/Codex sessions, fold in opencode/Gemini (same helpers + condition as""",
    ),
    (
        "session_count includes cloud staging imports (single-repo)",
        """  local store_count="${PAXEL_STORE_SESSIONS:-0}"
  local session_count=$((claude_count + codex_standalone_count + opencode_count + gemini_count + vscode_count + antigravity_count + store_count))

  if [ "$session_count" -eq 0 ]; then""",
        """  local cursor_import_count=0
  if [ -n "${PAXEL_CLOUD_AGENT_CURSOR_DIR:-}" ] && [ -d "$PAXEL_CLOUD_AGENT_CURSOR_DIR" ]; then
    cursor_import_count=$(find "$PAXEL_CLOUD_AGENT_CURSOR_DIR" -maxdepth 2 -path "*/_cursor_*/*.jsonl" 2>/dev/null | wc -l | tr -d ' ')
  fi
  local store_count="${PAXEL_STORE_SESSIONS:-0}"
  local session_count=$((claude_count + codex_standalone_count + opencode_count + gemini_count + vscode_count + antigravity_count + store_count + cursor_import_count))

  if [ "$session_count" -eq 0 ]; then""",
    ),
    (
        "auto-detect cloud staging without none-match prompt",
        """    elif [ -n "$cwd_remote" ] \\
      && { [ "${PAXEL_STORE_SESSIONS:-0}" -gt 0 ] || remote_has_agent_sessions "$cwd_remote"; }; then""",
        """    elif [ -n "${PAXEL_CLOUD_AGENT_CURSOR_DIR:-}" ] && [ -d "$PAXEL_CLOUD_AGENT_CURSOR_DIR" ] \\
      && [ -n "$(find "$PAXEL_CLOUD_AGENT_CURSOR_DIR" -maxdepth 2 -path '*/_cursor_*/*.jsonl' -print -quit 2>/dev/null)" ]; then
      CLAUDE_DIR="$filtered_dir"
      CLAUDE_MOUNT_SCOPE="filtered"
      MOUNT_LABEL="$match_label"
      selected_remote="$cwd_remote"
      if command -v jq >/dev/null 2>&1; then
        echo '{"version": 1, "directories": {}}' > "${filtered_dir}/_metadata.json"
      fi
      echo "Auto-detected project: ${match_label} (matched Cursor Cloud Agent staging; no Claude Code history here)" >&2
    elif [ -n "$cwd_remote" ] \\
      && { [ "${PAXEL_STORE_SESSIONS:-0}" -gt 0 ] || remote_has_agent_sessions "$cwd_remote"; }; then""",
    ),
    (
        "maybe_prescan_cursor_remotes allows cloud staging without local Cursor DB",
        """  _PAXEL_CURSOR_PRESCAN_DONE=1
  # jq gates BOTH Cursor sources; sqlite3 gates only the legacy DBs and is
  # handled inside collect_cursor_sessions — a jq-only host (Windows Git
  # Bash) still reads the ~/.cursor/projects transcripts, so the presence
  # floor must see those repos too.
  command -v jq >/dev/null 2>&1 || return 0
  [ -d "${CURSOR_DIR:-}" ] || [ -f "${CURSOR_GLOBAL_DB:-}" ] || [ -d "${CURSOR_PROJECTS_DIR:-}" ] || return 0""",
        """  _PAXEL_CURSOR_PRESCAN_DONE=1
  if [ -n "${PAXEL_CLOUD_AGENT_CURSOR_DIR:-}" ] && [ -d "$PAXEL_CLOUD_AGENT_CURSOR_DIR" ]; then
    local set="|" f r rn
    while IFS= read -r f; do
      [ -z "$f" ] && continue
      if command -v jq >/dev/null 2>&1; then
        r=$(head -1 "$f" | jq -r '._cursor_meta.git_remote // empty' 2>/dev/null || true)
      else
        r=""
      fi
      [ -z "$r" ] && continue
      rn=$(normalize_remote "$r")
      [ -z "$rn" ] && continue
      case "$set" in *"|${rn}|"*) ;; *) set="${set}${rn}|" ;; esac
    done < <(find "$PAXEL_CLOUD_AGENT_CURSOR_DIR" -path '*/_cursor_*/*.jsonl' 2>/dev/null)
    _PAXEL_CURSOR_REMOTES="$set"
    return 0
  fi
  # jq gates BOTH Cursor sources; sqlite3 gates only the legacy DBs and is
  # handled inside collect_cursor_sessions — a jq-only host (Windows Git
  # Bash) still reads the ~/.cursor/projects transcripts, so the presence
  # floor must see those repos too.
  command -v jq >/dev/null 2>&1 || return 0
  [ -d "${CURSOR_DIR:-}" ] || [ -f "${CURSOR_GLOBAL_DB:-}" ] || [ -d "${CURSOR_PROJECTS_DIR:-}" ] || return 0""",
    ),
    (
        "inject _paxel_should_run_cursor_extraction helper",
        """run_docker_analysis() {""",
        """_paxel_should_run_cursor_extraction() {
  if [ -n "${PAXEL_CLOUD_AGENT_CURSOR_DIR:-}" ] && [ -d "$PAXEL_CLOUD_AGENT_CURSOR_DIR" ]; then
    [ -n "$(find "$PAXEL_CLOUD_AGENT_CURSOR_DIR" -maxdepth 2 -path '*/_cursor_*/*.jsonl' -print -quit 2>/dev/null)" ] && return 0
  fi
  { [ -d "$CURSOR_DIR" ] || [ -f "$CURSOR_GLOBAL_DB" ] || [ -d "${CURSOR_PROJECTS_DIR:-}" ]; } && command -v jq &>/dev/null
}

run_docker_analysis() {""",
    ),
    (
        "docker cursor mount gate uses helper",
        """  if { [ -d "$CURSOR_DIR" ] || [ -f "$CURSOR_GLOBAL_DB" ] || [ -d "${CURSOR_PROJECTS_DIR:-}" ]; } && command -v jq &>/dev/null; then""",
        """  if _paxel_should_run_cursor_extraction; then""",
    ),
    (
        "missing-tools hint only when not using cloud staging",
        """  if { [ -d "$CURSOR_DIR" ] || [ -f "$CURSOR_GLOBAL_DB" ] || [ -d "${CURSOR_PROJECTS_DIR:-}" ]; } \\
     && ! command -v jq >/dev/null 2>&1; then""",
        """  if { [ -d "$CURSOR_DIR" ] || [ -f "$CURSOR_GLOBAL_DB" ] || [ -d "${CURSOR_PROJECTS_DIR:-}" ]; } \\
     && ! command -v jq >/dev/null 2>&1 \\
     && { [ -z "${PAXEL_CLOUD_AGENT_CURSOR_DIR:-}" ] || [ ! -d "$PAXEL_CLOUD_AGENT_CURSOR_DIR" ] || [ -z "$(find "$PAXEL_CLOUD_AGENT_CURSOR_DIR" -maxdepth 2 -path '*/_cursor_*/*.jsonl' -print -quit 2>/dev/null)" ]; }; then""",
    ),
]


# A unique substring of each replacement. Checked before the anchor so a second
# run skips work even though the original anchor text is gone.
MARKERS = [
    "Cursor Cloud Agent: ${cloud_count} sessions imported from staging",
    "codex_main_count + cursor_import_count",
    "store_count + cursor_import_count",
    "matched Cursor Cloud Agent staging; no Claude Code history here",
    "find \"$PAXEL_CLOUD_AGENT_CURSOR_DIR\" -path '*/_cursor_*/*.jsonl' 2>/dev/null",
    "_paxel_should_run_cursor_extraction() {",
    "if _paxel_should_run_cursor_extraction; then",
    '[ -z "${PAXEL_CLOUD_AGENT_CURSOR_DIR:-}" ] || [ ! -d "$PAXEL_CLOUD_AGENT_CURSOR_DIR" ]',
]


def script_version(text: str) -> str:
    match = re.search(r'PAXEL_SCRIPT_VERSION="([^"]+)"', text)
    if match:
        return match.group(1)
    return "unknown"


def file_identity(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    version = script_version(data.decode("utf-8", "replace"))
    return version, digest


def patch_upload_script(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    found_version = script_version(text)
    applied: list[str] = []

    if len(MARKERS) != len(PATCHES):
        raise RuntimeError("Patch markers and patches are out of sync")

    for (label, old, new), marker in zip(PATCHES, MARKERS):
        if marker in text:
            applied.append(f"skip (already applied): {label}")
            continue
        if old not in text:
            raise ValueError(
                f"Paxel upload.sh {found_version} changed; patch '{label}' no longer matches. "
                "Nothing was uploaded. Please open an issue."
            )
        text = text.replace(old, new, 1)
        applied.append(label)

    path.write_text(text, encoding="utf-8")
    return applied


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Patch Paxel upload.sh for Cursor Cloud Agent imports.")
    parser.add_argument("upload_script", help="Path to downloaded Paxel upload.sh")
    parser.add_argument(
        "--print-identity",
        action="store_true",
        help="Print '<version> <sha256>' and do not modify the file",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    upload_script = Path(args.upload_script).expanduser().resolve()

    if not upload_script.is_file():
        print(f"Upload script not found: {upload_script}", file=sys.stderr)
        return 1

    if args.print_identity:
        version, digest = file_identity(upload_script)
        print(f"{version} {digest}")
        return 0

    try:
        applied = patch_upload_script(upload_script)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    for label in applied:
        print(label)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
