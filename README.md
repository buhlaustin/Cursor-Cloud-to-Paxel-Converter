# Cursor Cloud to Paxel Converter

Get your Cursor Cloud Agent sessions into [Paxel by YC](https://paxel.ycombinator.com). Paxel's official uploader only reads local transcripts, and it says it doesn't support hosted cloud agents yet.

## Proof it works

[Public Paxel report, 28 sessions, Nov 28, 2026](https://paxel.ycombinator.com/results/biiidmhd), built from Cursor Cloud sessions through this converter.

This started as a problem I hit in July 2026 ([July report](https://paxel.ycombinator.com/results/v9ozyygc)).

## Quickstart

You need Python 3.9+ (`str.removeprefix`), bash, curl, and Docker. Paxel runs the analysis in Docker. Read the scripts before you run them. Do not pipe a remote script into a shell.

```bash
git clone https://github.com/buhlaustin/Cursor-Cloud-to-Paxel-Converter.git
cd Cursor-Cloud-to-Paxel-Converter
git checkout v0.2.0
```

`v0.2.0` is the release tag proposed for this cleanup. It is not created in the repository yet. Until that tag exists, check out the commit you have read, then run the scripts from that checkout.

1. Export Cloud Agent transcripts for **your** repository. From a Cursor Agent, call `batch-fetch-details` with `includeTranscripts: true`, or assemble the export by hand. See [Exporting transcripts](docs/exporting-transcripts.md).
2. Dry-run. This converts, scans for secrets, downloads the pinned Paxel uploader, and applies the patches. It does not upload.

```bash
./paxel-upload-with-cloud-agents.sh /path/to/your/project --dry-run --since 2m
```

3. Upload from that same project directory:

```bash
./paxel-upload-with-cloud-agents.sh /path/to/your/project --since 2m
```

From a Cursor Agent that can call the Cloud MCP tools, `./automate-bridge.sh /path/to/your/project --since 2m` merges the latest MCP export and then runs the same upload.

For several repositories, copy [`examples/multi-repo/repos.example.json`](examples/multi-repo/repos.example.json), replace the placeholders, and run `examples/multi-repo/run.sh` with that file. The example config does not name any real repository.

## Example output

```text
~/.paxel/cloud-agent-cursor-staging/
  .paxel-bridge-staging
  _metadata.json
  manifest.json
  _cursor_<project>_<hash>/
    bc-<agent-id>.jsonl
```

```json
{"type": "user", "message": {"role": "user", "content": "The key is [REDACTED:openai_key]"}, "timestamp": "2024-04-01T00:00:00Z", "_cursor_meta": {"composerId": "bc-example", "workspace": "/path/to/your/project", "git_remote": "https://github.com/<owner>/<repo>", "agent_type": "cursor", "cloud_agent_name": "Example session"}}
```

Git remotes are normalized to `https://host/owner/repo` with any URL userinfo removed.

## Privacy and secrets

Before anything is written into staging JSONL, the converter redacts text in user messages, assistant text, thinking, tool inputs, and tool results when it matches:

| Kind | Examples |
|------|----------|
| `openai_key` | `sk-…`, `sk-proj-…` |
| `github_token` | `ghp_`, `gho_`, `ghu_`, `ghs_`, `github_pat_` |
| `aws_access_key` | `AKIA…`, `ASIA…` |
| `slack_token` | `xoxb-`, `xoxa-`, `xoxp-`, `xoxr-`, `xoxs-` |
| `google_api_key` | `AIza…` |
| `stripe_key` | `sk_live_`, `rk_live_` |
| `pem_private_key` | PEM `PRIVATE KEY` blocks |
| `jwt` | `eyJ….….…` |
| `bearer_token` | `Authorization: Bearer …` |
| `env_assignment` | `KEY=`, `TOKEN=`, `PASSWORD=`, `SECRET=` assignments |
| `url_credentials` | `https://user:pass@host` |

Matches become `[REDACTED:<kind>]`. HTTPS git remotes also lose their userinfo, so a token in `https://user:token@host/org/repo.git` does not land in `_metadata.json` or `_cursor_meta.git_remote`.

This is best-effort pattern matching. It does not catch every secret, password written out in prose, or private source code. Treat exports as sensitive.

The upload wrapper scans the staging directory and prints counts by kind and file. It does not print secret values. If anything was redacted, or a raw pattern is still present, the upload stops until you pass `--yes` or set `PAXEL_BRIDGE_ASSUME_REDACTED=1`. `--dry-run` converts and scans, then stops.

Do not commit transcript exports. `refresh-repo-export.sh` and `automate-bridge.sh --commit-export` / `--push-export` refuse to commit unless you pass `--i-understand-exports-may-contain-secrets`. They scan the export before zipping. By default, merging an MCP export copies only `transcript.json` (and `index.json`) per agent. `setup.log` and diff files stay out unless you pass `--include-extra-files`.

Paxel sends transcript excerpts to LLM providers for scoring. Its [data-handling page](https://paxel.ycombinator.com/data-handling) says condensed transcript text goes to Anthropic Claude and OpenAI GPT (routed through a YC proxy, including Microsoft Foundry) and that excerpts are embedded via Google.

## Limitations

- **Unofficial.** Not endorsed by Cursor or Y Combinator. Paxel's `upload.sh` can change and break the patches.
- **Pinned upstream.** Patches are checked against the version and sha256 in [`paxel-upstream.json`](paxel-upstream.json) (currently `0.3.102.4`). A different file prints a warning that names both versions, and the patches are still attempted. If any anchor is missing, the tool stops before upload and names the script version it found. There is no flag to upload past a broken patch.
- **Local Cursor sessions are not collected when cloud staging has sessions.** The proven `collect_cursor_sessions` patch copies cloud JSONL and then returns. The prescan patch returns as soon as the staging directory exists. Desktop Cursor history is not added on that run. That is the behavior that produced the published reports. See [Architecture](docs/architecture.md).
- **Redaction is not a guarantee.** See above.
- **No incremental conversion.** Merge skips agents already in the export. Each upload re-converts the agents that are there.

## Documentation

| Guide | Description |
|-------|-------------|
| [Getting started](docs/getting-started.md) | Install, export, and run your first upload |
| [Exporting transcripts](docs/exporting-transcripts.md) | MCP workflow, object layout, and JSONL |
| [Architecture](docs/architecture.md) | Pipeline, eight patches, and privacy |
| [Reference](docs/reference.md) | CLI flags, env vars, formats, tool mapping |
| [Troubleshooting](docs/troubleshooting.md) | Common errors and fixes |

## License

MIT © 2026 Austin Buhl
