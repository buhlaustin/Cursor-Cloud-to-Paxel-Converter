# Troubleshooting

Common issues and how to resolve them.

## Export and conversion

### `Export directory not found`

The wrapper could not find `cloud-agent-transcripts-export`.

**Fix:**

1. Export transcripts first (see [Exporting transcripts](exporting-transcripts.md))
2. Place the directory at `<project>/cloud-agent-transcripts-export`, or
3. Set `EXPORT_DIR=/path/to/export` before running the wrapper

### `Missing index file: .../index.json`

The export directory exists but lacks `index.json`.

**Fix:** Ensure your export includes `index.json` with an `agents` array. If using MCP `batch-fetch-details`, the tool writes this automatically.

### `No agents listed in index.json`

`index.json` exists but the `agents` array is empty.

**Fix:** Re-run `batch-fetch-details` with valid `bc_ids`, or add agent entries manually.

### `Missing transcript for bc-...`

An agent is listed in `index.json` but has no `transcript.json`.

**Fix:**

- Call `batch-fetch-details` with `include_transcripts: true`
- Ensure the directory is named `bc-<id>/` or `<id>/`
- Remove agents without transcripts from `index.json`

### `Converted 0 cloud agent session(s)`

Conversion ran but no sessions were written.

**Causes:**

- All transcripts have empty `messages` arrays
- Transcript JSON is malformed

**Fix:** Open `transcript.json` and verify it contains `messages` with `user`, `assistant`, or `tool` roles.

### `Conversion failed: ... JSONDecodeError` or `Extra data`

A transcript or index file is not valid JSON. `Extra data: line 2 column 1` means the file is JSONL (one object per line), which the converter now reads. If you still see that error, a line in the JSONL file is not valid JSON.

**Fix:** For a single JSON document, validate with `python3 -m json.tool <file>`. For JSONL, check each line.

### `Refusing to clear ... not empty Paxel bridge staging`

`--output-dir` already contains files that are not `_cursor_*` JSONL, `_metadata.json`, `manifest.json`, or `.paxel-bridge-staging`. The converter will not delete that directory.

**Fix:** Pass a dedicated `--output-dir`, or remove the unrelated files yourself.

### `Refusing to upload without confirmation`

The secret scan found redaction markers or raw secret patterns, and the run is non-interactive.

**Fix:** Read the scan summary (it has counts, not secret values). Re-run with `--yes` or `PAXEL_BRIDGE_ASSUME_REDACTED=1` if you still want to upload. `--dry-run` stops without uploading.

### `Refusing to commit transcript exports`

`refresh-repo-export.sh` or `--commit-export` was used without `--i-understand-exports-may-contain-secrets`.

**Fix:** Prefer not committing exports. Pass the flag only when you accept that the zip can contain secrets.

## Paxel upload

### `Paxel upload.sh <version> changed; patch '<label>' no longer matches`

The downloaded `upload.sh` does not contain that patch's anchor, and the edit is not already applied. Nothing was uploaded.

A version or sha256 mismatch alone is a warning. The upload stops only when an anchor is missing.

**Fix:** Open an issue on the [GitHub repo](https://github.com/buhlaustin/Cursor-Cloud-to-Paxel-Converter) with the found version and the patch label. Do not point the uploader at a half-patched script.

### Docker not running

Paxel requires Docker for session analysis.

**Fix:**

```bash
docker info   # should succeed
```

Start Docker Desktop or the Docker daemon, then retry.

### `YC_TOKEN is not set` warning

Informational only. Paxel can authenticate via browser.

**Fix (optional):** Set `YC_TOKEN` if you have a Paxel API token:

```bash
export YC_TOKEN="your-token"
```

### Sessions don't appear in Paxel

**Checklist:**

1. Did conversion report `Converted N cloud agent session(s)` with N > 0?
2. Is `PAXEL_CLOUD_AGENT_CURSOR_DIR` pointing at the staging directory? (The wrapper sets this automatically.)
3. Does the git remote in staging match your Paxel project? Run:

   ```bash
   head -1 ~/.paxel/cloud-agent-cursor-staging/_cursor_*/*.jsonl | python3 -m json.tool
   ```

   and verify `_cursor_meta.git_remote` matches your repo.

4. Try `--since all` to include older sessions:

   ```bash
   ./paxel-upload-with-cloud-agents.sh /path/to/project --since all
   ```

### Wrong project selected in Paxel

Paxel auto-detects projects by git remote. If you have multiple remotes or a fork:

**Fix:** Pass an explicit git remote to the converter:

```bash
python3 convert-cloud-agent-transcripts-to-paxel.py \
  --export-dir cloud-agent-transcripts-export \
  --workspace /path/to/project \
  --git-remote https://github.com/org/correct-repo
```

## MCP export

### `batch-fetch-details` returns no agents

**Causes:**

- `bc_ids` don't match accessible agents
- Agents are on a different repository than the current environment

**Fix:** Call `list-cloud-agents` first to get valid `bcId` values for your repo.

### Transcripts too large

Cloud Agent transcripts can be very large.

**Fix:**

- Export fewer agents per batch (max 50 per `batch-fetch-details` call)
- Filter with `created_after` or `did_make_code_changes: true` in `list-cloud-agents`

## General

### Re-running the upload

Each conversion **clears** the staging directory. Re-export and re-run the wrapper to pick up new Cloud Agent sessions.

### Getting help

1. Check [Getting started](getting-started.md) and [Reference](reference.md)
2. Run conversion manually to isolate the failure:

   ```bash
   python3 convert-cloud-agent-transcripts-to-paxel.py \
     --export-dir cloud-agent-transcripts-export \
     --workspace /path/to/project
   ```

3. Open an issue at [github.com/buhlaustin/Cursor-Cloud-to-Paxel-Converter](https://github.com/buhlaustin/Cursor-Cloud-to-Paxel-Converter/issues) with the error message and steps to reproduce
