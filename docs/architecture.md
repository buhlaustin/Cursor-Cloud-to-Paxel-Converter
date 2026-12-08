# Architecture

How the Cursor Cloud to Paxel bridge works end to end.

## Problem

Paxel ingests AI coding session transcripts to help Y Combinator founders reflect on how they build. Its official `upload.sh` collects sessions from local tools:

| Source | Location |
|--------|----------|
| Claude Code | `~/.claude/` |
| Codex | `~/.codex/` |
| Desktop Cursor | `workspaceStorage` and `~/.cursor/projects` |
| OpenCode, Gemini, VS Code, Antigravity | Various local paths |

Cursor Cloud Agents run in remote pods. Their transcripts are not in those local directories. This converter closes that gap for the export formats below.

## Pipeline overview

```mermaid
flowchart LR
    A[Cloud Agent transcripts] --> B[MCP batch-fetch or JSONL files]
    B --> C[merge-cloud-agent-export.py]
    C --> D[Project export]
    D --> E[convert-cloud-agent-transcripts-to-paxel.py]
    E --> F[Staging JSONL]
    G[Pinned Paxel upload.sh] --> H[patch-paxel-for-cloud-agents.py]
    H --> I[Patched upload.sh]
    F --> I
    I --> J[Paxel Docker analysis]
    J --> K[Paxel by YC]
```

`automate-bridge.sh` runs merge, then `paxel-upload-with-cloud-agents.sh` (convert, secret scan, patch, upload). `--dry-run` stops before the patched uploader runs.

## Export formats

The converter keeps the original object parser and adds JSONL as a second input.

| Layout | Shape |
|--------|--------|
| Documented object | `index.json` plus `bc-<id>/transcript.json`, a JSON object with a `messages` array |
| Flat JSONL | `bc-<id>.jsonl` in the export directory, one message per line |
| JSONL in an agent directory | `bc-<id>/*.jsonl` or `transcript.jsonl` |

`transcript.json` is parsed with `json.loads` first. A file that is one JSON document, including the pretty-printed object layout, stays on that path. `Extra data` (a second JSON value) is read as JSONL. If `index.json` is missing, the agent list is derived from `bc-*` files and directories. An empty `index.json` is still an error.

### What batch-fetch writes today

Checked on 2026-12-08 with Cursor Cloud `batch-fetch-details` (`includeTranscripts: true`) for one agent:

- Directory: `/tmp/cursor/cloud-agent-transcripts/<utc-timestamp>-<suffix>/`
- `index.json` is `{"agents":[...]}`. Each agent includes `bcId`, `name`, `repoUrl`, `status`, and `createdAtMs` (milliseconds). There is no `createdAt` string on that payload.
- `bc-<id>/transcript.json` is one JSON object, `{"messages":[...]}`, not JSONL.
- Messages use `role` `user`, `assistant`, or `tool`.
- User and assistant messages observed that day had `text` and/or `thinking` strings, plus `started_at_ms`, `completed_at_ms`, and `timestamp_ms`.
- Assistant `tool_calls` carry `tool_name`, `tool_call_id`, and usually `tool_args`.
- Tool messages carry `tool_result.value` (`contents`, `output`, `result`, or sometimes only `internal`).

The on-disk `bc-<id>.jsonl` layout (one message per line, user and assistant lines often without timestamps) is supported in addition to this object layout. It does not replace it.

## Converter

`convert-cloud-agent-transcripts-to-paxel.py`:

- Resolves the git remote from `origin` or `--git-remote`, turns `git@host:path` into `https://host/path`, strips a trailing `.git`, and strips userinfo from HTTPS URLs.
- Writes a bucket `_cursor_<projectName>_<hash6>/`.
- Puts `_cursor_meta` on the first JSONL line (`composerId`, `workspace`, `git_remote`, `agent_type`, `cloud_agent_name`).
- Maps tool names and remaps `target_file` / `path` to `file_path`, `relativeWorkspacePath` to `file_path`, and copies Bash `command` to `cmd`.
- Truncates tool results to 4000 characters. String fields `output`, `contents`, `result`, `text`, `content`, then `diff` are preferred over a JSON dump. A value that is only `internal` becomes `[internal]`, or the diff inside that object when it has one.
- Assistant `text` is unchanged when it is already a string. A `content` array of `{type:"text"}` is used only when `text` is missing.
- Redacts the strings written into each JSONL line. See [Privacy](#privacy-and-secrets).
- Refuses to delete an output directory unless it is empty or contains only staging files (`_cursor_*` JSONL, `_metadata.json`, `manifest.json`, `.paxel-bridge-staging`).

### Timestamps

When a message has `started_at_ms`, that value is used, then `completed_at_ms`, then `created_at_ms`. `timestamp_ms` is used only if those are absent. That keeps exports which already have timestamps on the same clock as before.

Missing timestamps are filled from the nearest message that has one (the closer neighbor, previous when the distance ties), then `createdAtMs` or `createdAt` on the agent, then the transcript file's mtime. The converter does not call `datetime.now`.

## Patcher

`paxel-upload-with-cloud-agents.sh` downloads `upload.sh` to a temp file and compares `PAXEL_SCRIPT_VERSION` and the sha256 with [`paxel-upstream.json`](../paxel-upstream.json). A mismatch prints both versions and both hashes. The eight patches are still attempted. If an anchor is missing, the patcher exits before the uploader runs:

```text
Paxel upload.sh <found version> changed; patch '<label>' no longer matches. Nothing was uploaded. Please open an issue.
```

There is no switch to upload past a missing anchor.

The eight edits are:

| # | Patch | Purpose |
|---|-------|---------|
| 1 | `collect_cursor_sessions()` | Copies JSONL from `PAXEL_CLOUD_AGENT_CURSOR_DIR` into Paxel's temp session dir |
| 2 | `session_count` (project picker) | Includes the cloud import count |
| 3 | `session_count` (single-repo) | Same for the single-repo path |
| 4 | Auto-detect | Skips the "none match" prompt when cloud staging has sessions |
| 5 | `maybe_prescan_cursor_remotes` | Reads git remotes from staging JSONL |
| 6 | `_paxel_should_run_cursor_extraction()` | Helper injected before `run_docker_analysis()` |
| 7 | Docker cursor mount gate | Uses the helper |
| 8 | Missing-tools hint | Suppressed when cloud staging is in use |

Re-running the patcher is idempotent. Each replacement has a marker that is checked **before** the original anchor. When the marker is already present, that edit is reported as `skip (already applied)` even though the anchor text is gone. A fresh `upload.sh` still needs every anchor. The replacement text itself is the set that produced the published reports.

### Local Cursor sessions

These patches do **not** merge cloud staging with desktop Cursor sessions.

- Patch 1 copies cloud JSONL and, when `cloud_count` is greater than zero, `return`s before the local `state.vscdb` and `~/.cursor/projects` extraction.
- Patch 5 reads remotes from the staging directory and `return`s before the local Cursor prescan whenever that directory exists.

Cloud sessions are therefore substituted for local Cursor sessions on that run, not added to them. Changing that return would change which sessions the published upload path sends to Paxel, so the replacements are left as they are. A test locks the early `return 0`.

The upstream script is not vendored. `upload.sh` has no SPDX header, `https://paxel.ycombinator.com/upload.sh.LICENSE` returns the script itself, and the Paxel terms cover the service rather than redistribution of the file. CI downloads the pinned script and skips the apply-and-reapply test if the checksum differs.

## Merger

`merge-cloud-agent-export.py` copies MCP `batch-fetch-details` output into a project export.

- It finds the latest `/tmp/cursor/cloud-agent-transcripts/<datetime-id>/` directory when `--source` is omitted.
- Agents already in `index.json` are skipped unless `--force`.
- `--force` counts those agents as updated. The previous check compared a bc id string with a list of agent dicts, so every forced agent was reported as added.
- By default each agent directory receives `transcript.json` or `transcript.jsonl`, plus `index.json` when that file is inside the agent directory. `setup.log` and diff files are not copied unless `--include-extra-files` is set.
- `--zip` and `--zip-only` scan the export for secret patterns before writing the zip, and print counts only.

## Privacy and secrets

Redaction runs on every string written into staging JSONL. The patterns and the `[REDACTED:<kind>]` form are listed in the [README](../README.md#privacy-and-secrets). It is best-effort. It will miss secrets that do not match those shapes, and it will sometimes redact a lookalike.

The upload wrapper scans the staging directory before it runs the patched uploader. Counts are printed by kind and file. Secret values are not printed. A non-empty scan requires `--yes` or `PAXEL_BRIDGE_ASSUME_REDACTED=1` unless you are on a TTY and confirm. `--dry-run` still scans, and it does not upload.

Committing an export is refused unless `--i-understand-exports-may-contain-secrets` is passed. The scan runs before the zip is written.

Paxel's [data-handling page](https://paxel.ycombinator.com/data-handling) says transcript excerpts are sent to LLM providers (Anthropic Claude and OpenAI GPT, through a YC proxy) for scoring and narrative analysis, and that excerpts are embedded with Google.

## Git remote matching

Paxel groups sessions by git remote. The converter:

1. Runs `git remote get-url origin` in the workspace, unless `--git-remote` is set.
2. Normalizes SSH (`git@github.com:org/repo.git`) to HTTPS (`https://github.com/org/repo`).
3. Strips `user:password@` from HTTPS URLs.
4. Strips a trailing `.git`.
5. Stores the result in `_cursor_meta.git_remote` and `_metadata.json`.

## Security notes

- The patcher edits a temp copy of `upload.sh`. It does not replace a script already on your `PATH`.
- Do not commit `YC_TOKEN` or transcript exports.
- The output directory wipe is limited to directories that already look like this bridge's staging.

## Limitations

- **Unofficial.** Paxel can ship an `upload.sh` whose anchors no longer match. The pin file records the last verified version.
- **Cloud staging replaces local Cursor collection** when the staging directory has sessions. See above.
- **No incremental conversion.** Merge is incremental. Conversion rewrites staging from the export on each run.
- **Unknown tool names** pass through unchanged.
