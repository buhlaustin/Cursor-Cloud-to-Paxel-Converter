#!/usr/bin/env python3
"""Convert Cursor Cloud Agent transcript exports to Paxel Cursor JSONL format."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from redact import redact_data, redact_text

TOOL_NAME_MAP = {
    "run_terminal_cmd": "Bash",
    "run_terminal_command_v2": "Bash",
    "Shell": "Bash",
    "read": "Read",
    "Read": "Read",
    "read_file": "Read",
    "read_file_v2": "Read",
    "write": "Edit",
    "StrReplace": "Edit",
    "Edit": "Edit",
    "edit_file": "Edit",
    "edit_file_v2": "Edit",
    "search_replace": "Edit",
    "Grep": "Grep",
    "grep": "Grep",
    "ripgrep_raw_search": "Grep",
    "Glob": "Glob",
    "glob_file_search": "Glob",
    "glob_file_search_v2": "Glob",
    "Task": "Task",
    "task_v2": "Task",
}

DEFAULT_EXPORT_DIR = "cloud-agent-transcripts-export"
DEFAULT_OUTPUT_DIR = Path.home() / ".paxel" / "cloud-agent-cursor-staging"
STAGING_MARKER = ".paxel-bridge-staging"
STAGING_FILES = {STAGING_MARKER, "_metadata.json", "manifest.json"}
UNKNOWN_TIMESTAMP = "1970-01-01T00:00:00Z"
_STRING_RESULT_KEYS = ("output", "contents", "result", "text", "content", "diff")


class UnsafeOutputDirError(ValueError):
    """Raised when the output directory is not safe to delete."""


def stable_hash6(value: str) -> str:
    return hashlib.md5(value.encode("utf-8")).hexdigest()[:6]


def normalize_git_remote(remote: str) -> str:
    remote = remote.strip()
    if not remote:
        return ""

    ssh_match = re.match(r"^git@([^:]+):(.+)$", remote)
    if ssh_match:
        host, path = ssh_match.groups()
        remote = f"https://{host}/{path}"
    else:
        ssh_url = re.match(r"^ssh://(?:[^@/]+@)?([^/]+)/(.+)$", remote)
        if ssh_url:
            host, path = ssh_url.groups()
            remote = f"https://{host}/{path}"
        else:
            remote = re.sub(
                r"^(https?://)(?:[^/@\s]+(?::[^/@\s]*)?@)",
                r"\1",
                remote,
                count=1,
                flags=re.IGNORECASE,
            )

    remote = re.sub(r"\.git$", "", remote, flags=re.IGNORECASE)
    return remote


def resolve_git_remote(workspace: Path, git_remote: str | None) -> str:
    if git_remote:
        return normalize_git_remote(git_remote)

    try:
        result = subprocess.run(
            ["git", "-C", str(workspace), "remote", "get-url", "origin"],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""

    return normalize_git_remote(result.stdout.strip())


def parse_time_to_ms(value: Any, *, allow_iso: bool = False) -> float | None:
    """Interpret a timestamp the way the original converter did: numbers are milliseconds."""
    if value is None or value is False:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        if re.fullmatch(r"-?\d+(?:\.\d+)?", stripped):
            number = float(stripped) if "." in stripped else int(stripped)
            return parse_time_to_ms(number)
        if not allow_iso:
            return None
        try:
            parsed = datetime.fromisoformat(stripped.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp() * 1000
    if isinstance(value, (int, float)):
        if not value:
            return None
        return float(value)
    return None


def ms_to_iso(timestamp_ms: int | float | None) -> str | None:
    if not timestamp_ms:
        return None
    try:
        return datetime.fromtimestamp(float(timestamp_ms) / 1000, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    except (OSError, OverflowError, ValueError):
        return None


def message_known_ms(message: dict[str, Any]) -> float | None:
    # started_at_ms wins over completed_at_ms, created_at_ms, and timestamp_ms.
    # That is the historical converter. timestamp_ms fills in only when the
    # earlier fields are missing, which keeps already-timestamped exports stable.
    for key in ("started_at_ms", "completed_at_ms", "created_at_ms", "timestamp_ms"):
        parsed = parse_time_to_ms(message.get(key))
        if parsed:
            return parsed
    return None


def _nearest_known_ms(index: int, known: list[float | None]) -> float | None:
    previous = next((pos for pos in range(index - 1, -1, -1) if known[pos] is not None), None)
    following = next((pos for pos in range(index + 1, len(known)) if known[pos] is not None), None)
    if previous is None and following is None:
        return None
    if previous is None:
        return known[following]
    if following is None:
        return known[previous]
    if (index - previous) <= (following - index):
        return known[previous]
    return known[following]


def resolve_timestamps(
    messages: list[Any],
    session_start_ms: float | None,
    file_mtime_ms: float | None,
) -> list[str]:
    """Fill only missing timestamps. Never substitute the current time."""
    known = [message_known_ms(message) if isinstance(message, dict) else None for message in messages]
    resolved: list[str] = []
    warned = False
    for index, timestamp_ms in enumerate(known):
        chosen = timestamp_ms
        if chosen is None:
            chosen = _nearest_known_ms(index, known)
        if chosen is None:
            chosen = session_start_ms or file_mtime_ms
        iso = ms_to_iso(chosen) if chosen else None
        if iso is None:
            if not warned:
                print(
                    "Warning: a message had no timestamp and no session start or file time. "
                    f"Used {UNKNOWN_TIMESTAMP} instead of the current time.",
                    file=sys.stderr,
                )
                warned = True
            iso = UNKNOWN_TIMESTAMP
        resolved.append(iso)
    return resolved


def canon_tool_name(name: str | None) -> str:
    if not name:
        return "tool"
    return TOOL_NAME_MAP.get(name, name)


def remap_tool_input(tool_name: str, tool_args: dict[str, Any] | None) -> dict[str, Any]:
    payload = dict(tool_args or {})
    if tool_name == "Read":
        if "target_file" in payload and "file_path" not in payload:
            payload["file_path"] = payload.pop("target_file")
        if "path" in payload and "file_path" not in payload:
            payload["file_path"] = payload.pop("path")
    elif tool_name == "Edit":
        if "relativeWorkspacePath" in payload and "file_path" not in payload:
            payload["file_path"] = payload.pop("relativeWorkspacePath")
        if "target_file" in payload and "file_path" not in payload:
            payload["file_path"] = payload.pop("target_file")
    elif tool_name == "Bash":
        if "command" in payload and "cmd" not in payload:
            payload["cmd"] = payload["command"]
    return payload


def _string_from_mapping(mapping: dict[str, Any]) -> str | None:
    for key in _STRING_RESULT_KEYS:
        candidate = mapping.get(key)
        if isinstance(candidate, str) and candidate:
            return candidate
    return None


def extract_tool_result_text(tool_result: Any) -> str:
    if tool_result is None:
        return ""

    if isinstance(tool_result, str):
        return tool_result[:4000]

    if isinstance(tool_result, dict):
        value = tool_result.get("value")
        if isinstance(value, dict):
            extracted = _string_from_mapping(value)
            if extracted:
                return extracted[:4000]
            internal = value.get("internal")
            if "internal" in value and _string_from_mapping(value) is None:
                if isinstance(internal, dict):
                    nested = _string_from_mapping(internal)
                    if nested:
                        return nested[:4000]
                if not any(isinstance(item, str) and item for item in value.values()):
                    return "[internal]"
        extracted = _string_from_mapping(tool_result)
        if extracted:
            return extracted[:4000]

    try:
        return json.dumps(tool_result, ensure_ascii=False)[:4000]
    except TypeError:
        return str(tool_result)[:4000]


def _join_text_parts(parts: list[Any]) -> str:
    return " ".join(
        part.get("text", "")
        for part in parts
        if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str)
    )


def user_text(message: dict[str, Any]) -> str:
    text = message.get("text") or message.get("content") or ""
    if isinstance(text, list):
        text = _join_text_parts(text)
    return str(text) if text else ""


def assistant_text(message: dict[str, Any]) -> str | None:
    text = message.get("text")
    if isinstance(text, list):
        text = _join_text_parts(text)
    if isinstance(text, str) and text:
        return text
    content = message.get("content")
    if isinstance(content, str) and content:
        return content
    if isinstance(content, list):
        parts = [
            part.get("text", "")
            for part in content
            if isinstance(part, dict)
            and part.get("type") == "text"
            and isinstance(part.get("text"), str)
            and part.get("text")
        ]
        if parts:
            return "\n".join(parts)
    if isinstance(text, str):
        return text
    return None


def assistant_thinking(message: dict[str, Any]) -> str | None:
    thinking = message.get("thinking")
    if isinstance(thinking, str) and thinking:
        return thinking
    content = message.get("content")
    if isinstance(content, list) and not thinking:
        parts = []
        for part in content:
            if not isinstance(part, dict) or part.get("type") not in {"thinking", "reasoning"}:
                continue
            value = part.get("thinking") if isinstance(part.get("thinking"), str) else part.get("text")
            if isinstance(value, str) and value:
                parts.append(value)
        if parts:
            return "\n".join(parts)
    return None


def make_user_line(text: str, timestamp: str) -> dict[str, Any]:
    return {
        "type": "user",
        "message": {"role": "user", "content": text},
        "timestamp": timestamp,
    }


def make_assistant_line(
    text: str | None,
    thinking: str | None,
    tool_calls: list[dict[str, Any]],
    timestamp: str,
) -> dict[str, Any] | None:
    content: list[dict[str, Any]] = []
    if thinking:
        content.append({"type": "thinking", "thinking": thinking})
    if text:
        content.append({"type": "text", "text": text})
    for tool_call in tool_calls:
        tool_name = canon_tool_name(tool_call.get("tool_name"))
        tool_args = tool_call.get("tool_args") or {}
        entry: dict[str, Any] = {
            "type": "tool_use",
            "name": tool_name,
            "input": remap_tool_input(tool_name, tool_args),
        }
        tool_call_id = tool_call.get("tool_call_id")
        if tool_call_id:
            entry["id"] = tool_call_id
        content.append(entry)

    if not content:
        return None

    return {
        "type": "assistant",
        "message": {"role": "assistant", "content": content},
        "timestamp": timestamp,
    }


def make_tool_result_line(
    tool_call_id: str | None,
    tool_result: Any,
    timestamp: str,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "type": "tool_result",
        "content": extract_tool_result_text(tool_result),
    }
    if tool_call_id:
        entry["tool_use_id"] = tool_call_id
    return {
        "type": "user",
        "message": {"role": "user", "content": [entry]},
        "timestamp": timestamp,
    }


def convert_transcript(
    transcript: dict[str, Any],
    *,
    composer_id: str,
    workspace: str,
    git_remote: str,
    cloud_agent_name: str,
    session_start_ms: float | None = None,
    file_mtime_ms: float | None = None,
) -> list[dict[str, Any]]:
    messages = transcript.get("messages", [])
    if not isinstance(messages, list):
        return []
    timestamps = resolve_timestamps(messages, session_start_ms, file_mtime_ms)
    lines: list[dict[str, Any]] = []

    for message, timestamp in zip(messages, timestamps):
        if not isinstance(message, dict):
            continue
        role = message.get("role")

        if role == "user":
            text = user_text(message)
            if text:
                lines.append(make_user_line(text, timestamp))
            continue

        if role == "assistant":
            assistant_line = make_assistant_line(
                assistant_text(message),
                assistant_thinking(message),
                message.get("tool_calls") or [],
                timestamp,
            )
            if assistant_line:
                lines.append(assistant_line)
            continue

        if role == "tool":
            lines.append(
                make_tool_result_line(
                    message.get("tool_call_id"),
                    message.get("tool_result"),
                    timestamp,
                )
            )

    if not lines:
        return []

    meta = {
        "composerId": composer_id,
        "workspace": workspace,
        "git_remote": git_remote,
        "agent_type": "cursor",
        "cloud_agent_name": cloud_agent_name,
    }
    lines[0] = {**lines[0], "_cursor_meta": meta}
    redacted: list[dict[str, Any]] = []
    for line in lines:
        new_line, _counts = redact_data(line)
        redacted.append(new_line)
    return redacted


def directory_is_staging(output_dir: Path) -> bool:
    if not output_dir.exists():
        return True
    if not output_dir.is_dir():
        return False
    for child in output_dir.iterdir():
        if child.name in STAGING_FILES and child.is_file():
            continue
        if child.is_dir() and child.name.startswith("_cursor_"):
            for sub in child.rglob("*"):
                if sub.is_file() and sub.suffix != ".jsonl":
                    return False
            continue
        return False
    return True


def clear_output_dir(output_dir: Path) -> None:
    if output_dir.exists() and not directory_is_staging(output_dir):
        raise UnsafeOutputDirError(
            f"Refusing to clear {output_dir}: it is not empty Paxel bridge staging. "
            "Only a directory that is empty or contains only _cursor_* sessions, "
            "_metadata.json, manifest.json, and the staging marker is removed."
        )
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / STAGING_MARKER).write_text("paxel-bridge staging\n", encoding="utf-8")


def load_index_agents(export_dir: Path) -> list[dict[str, Any]] | None:
    index_path = export_dir / "index.json"
    if not index_path.is_file():
        return None
    with index_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    agents = payload.get("agents", [])
    if not agents:
        raise ValueError(f"No agents listed in {index_path}")
    return agents


def discover_agents(export_dir: Path) -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}

    def add(bc_id: str) -> None:
        normalized = bc_id if bc_id.startswith("bc-") else f"bc-{bc_id}"
        if normalized not in found:
            found[normalized] = {"bcId": normalized, "name": normalized}

    for path in sorted(export_dir.glob("bc-*.jsonl")):
        if path.is_file():
            add(path.stem)
    for path in sorted(export_dir.iterdir()):
        if not path.is_dir() or not path.name.startswith("bc-"):
            continue
        has_transcript = any(
            candidate.is_file()
            for candidate in (
                path / "transcript.json",
                path / "transcript.jsonl",
                *path.glob("*.jsonl"),
            )
        )
        if has_transcript:
            add(path.name)
    if not found:
        raise ValueError(f"No agents found in {export_dir} (missing index.json and bc-* transcripts)")
    return list(found.values())


def load_agents(export_dir: Path) -> list[dict[str, Any]]:
    indexed = load_index_agents(export_dir)
    if indexed is not None:
        return indexed
    return discover_agents(export_dir)


def transcript_path_for_agent(export_dir: Path, bc_id: str) -> Path:
    bare = bc_id.removeprefix("bc-")
    dir_names = []
    for name in (bc_id, f"bc-{bare}", bare):
        if name not in dir_names:
            dir_names.append(name)
    candidates: list[Path] = []
    for name in dir_names:
        agent_dir = export_dir / name
        candidates.extend(
            [
                agent_dir / "transcript.json",
                agent_dir / "transcript.jsonl",
            ]
        )
    candidates.extend(
        [
            export_dir / f"{bc_id}.jsonl",
            export_dir / f"bc-{bare}.jsonl",
        ]
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    for name in dir_names:
        agent_dir = export_dir / name
        if agent_dir.is_dir():
            jsonl_files = sorted(path for path in agent_dir.glob("*.jsonl") if path.is_file())
            if jsonl_files:
                return jsonl_files[0]
    raise FileNotFoundError(f"Missing transcript for {bc_id} in {export_dir}")


def _messages_from_payload(payload: Any, path: Path) -> list[Any]:
    if isinstance(payload, dict) and isinstance(payload.get("messages"), list):
        return list(payload["messages"])
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict) and payload.get("role"):
        return [payload]
    raise ValueError(f"Unrecognized transcript object in {path}")


def _messages_from_jsonl(text: str, path: Path) -> list[Any]:
    messages: list[Any] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno}: {exc}") from exc
        if isinstance(payload, dict) and isinstance(payload.get("messages"), list) and "role" not in payload:
            messages.extend(payload["messages"])
        else:
            messages.append(payload)
    if not messages:
        raise ValueError(f"No JSONL messages in {path}")
    return messages


def load_messages(path: Path) -> list[Any]:
    text = path.read_text(encoding="utf-8-sig")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return _messages_from_jsonl(text, path)
    return _messages_from_payload(payload, path)


def session_start_ms(agent: dict[str, Any]) -> float | None:
    if agent.get("createdAtMs"):
        return parse_time_to_ms(agent.get("createdAtMs"))
    return parse_time_to_ms(agent.get("createdAt"), allow_iso=True)


def convert_exports(
    export_dir: Path,
    output_dir: Path,
    workspace: Path,
    git_remote: str | None,
) -> dict[str, Any]:
    workspace = workspace.resolve()
    export_dir = export_dir.resolve()
    output_dir = output_dir.resolve()
    if output_dir in {export_dir, workspace}:
        raise UnsafeOutputDirError(
            f"Refusing to clear {output_dir}: it is the export directory or the workspace."
        )
    resolved_remote = resolve_git_remote(workspace, git_remote)
    resolved_remote, _remote_counts = redact_text(resolved_remote)
    project_name = workspace.name or "project"
    bucket_name = f"_cursor_{project_name}_{stable_hash6(str(workspace))}"
    bucket_dir = output_dir / bucket_name

    clear_output_dir(output_dir)
    bucket_dir.mkdir(parents=True, exist_ok=True)

    manifest_sessions: list[dict[str, Any]] = []
    converted = 0

    for agent in load_agents(export_dir):
        bc_id = agent.get("bcId")
        if not bc_id:
            continue

        transcript_path = transcript_path_for_agent(export_dir, str(bc_id))
        messages = load_messages(transcript_path)
        transcript = {"messages": messages}
        cloud_agent_name = agent.get("name") or bc_id
        lines = convert_transcript(
            transcript,
            composer_id=str(bc_id),
            workspace=str(workspace),
            git_remote=resolved_remote,
            cloud_agent_name=str(cloud_agent_name),
            session_start_ms=session_start_ms(agent),
            file_mtime_ms=transcript_path.stat().st_mtime * 1000,
        )
        if not lines:
            continue

        output_file = bucket_dir / f"{bc_id}.jsonl"
        with output_file.open("w", encoding="utf-8") as handle:
            for line in lines:
                handle.write(json.dumps(line, ensure_ascii=False) + "\n")

        manifest_sessions.append(
            {
                "bcId": bc_id,
                "cloud_agent_name": cloud_agent_name,
                "jsonl": f"{bucket_name}/{bc_id}.jsonl",
                "source_transcript": str(transcript_path),
            }
        )
        converted += 1

    metadata = {
        "version": 1,
        "directories": {
            bucket_name: {
                "git_remote": resolved_remote,
                "cwd": str(workspace),
            }
        },
    }
    with (output_dir / "_metadata.json").open("w", encoding="utf-8") as handle:
        json.dump(metadata, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    manifest = {
        "version": 1,
        "workspace": str(workspace),
        "git_remote": resolved_remote,
        "bucket": bucket_name,
        "session_count": converted,
        "sessions": manifest_sessions,
    }
    with (output_dir / "manifest.json").open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    return manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert Cursor Cloud Agent transcript exports to Paxel JSONL staging files."
    )
    parser.add_argument(
        "--export-dir",
        default=DEFAULT_EXPORT_DIR,
        help=f"Directory containing index.json and bc-*/transcript.json, or bc-*.jsonl (default: {DEFAULT_EXPORT_DIR})",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help=f"Staging output directory (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "--workspace",
        required=True,
        help="Absolute path to the project workspace",
    )
    parser.add_argument(
        "--git-remote",
        default=None,
        help="Optional git remote override (otherwise read from workspace origin)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    export_dir = Path(args.export_dir).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()
    workspace = Path(args.workspace).expanduser().resolve()

    if not export_dir.is_dir():
        print(f"Export directory not found: {export_dir}", file=sys.stderr)
        return 1
    if not workspace.is_dir():
        print(f"Workspace not found: {workspace}", file=sys.stderr)
        return 1

    try:
        manifest = convert_exports(export_dir, output_dir, workspace, args.git_remote)
    except (FileNotFoundError, ValueError, json.JSONDecodeError, UnsafeOutputDirError) as exc:
        print(f"Conversion failed: {exc}", file=sys.stderr)
        return 1

    print(
        f"Converted {manifest['session_count']} cloud agent session(s) "
        f"to {output_dir / manifest['bucket']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
