#!/usr/bin/env python3
"""Best-effort secret redaction and pre-upload scanning.

Patterns are intentionally narrow. A clean scan does not prove a transcript
is safe to publish or to send to an LLM.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Callable

MARKER_RE = re.compile(r"\[REDACTED:([a-z0-9_]+)\]")

_PEM_RE = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+)?PRIVATE KEY-----.*?-----END (?:[A-Z0-9 ]+)?PRIVATE KEY-----",
    re.DOTALL,
)
_BEARER_RE = re.compile(r"(?i)Authorization[ \t]*:[ \t]*Bearer[ \t]+\S+")
_URL_CRED_RE = re.compile(r"(https?://)([^/\s:@]+):([^/\s@]+)@")
_OPENAI_PROJ_RE = re.compile(r"(?<![A-Za-z0-9])sk-proj-[A-Za-z0-9_-]{16,}")
_OPENAI_RE = re.compile(r"(?<![A-Za-z0-9])sk-(?!proj-)[A-Za-z0-9_-]{16,}")
_GITHUB_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}"
)
_AWS_RE = re.compile(r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}")
_SLACK_RE = re.compile(r"(?<![A-Za-z0-9])xox[baprs]-[A-Za-z0-9-]{10,}")
_GOOGLE_RE = re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_-]{35}")
_STRIPE_RE = re.compile(r"(?<![A-Za-z0-9])(?:sk|rk)_live_[A-Za-z0-9]{8,}")
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")
_ENV_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9])([A-Za-z_][A-Za-z0-9_]*(?:KEY|TOKEN|PASSWORD|SECRET))"
    r"[ \t]*=[ \t]*(['\"]?)([^\s'\"]+)\2"
)


def _url_repl(match: re.Match[str]) -> str:
    return f"{match.group(1)}[REDACTED:url_credentials]@"


# Applied in order. More specific tokens come before broader ones.
_REPLACEMENTS: list[tuple[re.Pattern[str], Callable[[re.Match[str]], str] | str, str]] = [
    (_PEM_RE, "[REDACTED:pem_private_key]", "pem_private_key"),
    (_BEARER_RE, "[REDACTED:bearer_token]", "bearer_token"),
    (_URL_CRED_RE, _url_repl, "url_credentials"),
    (_OPENAI_PROJ_RE, "[REDACTED:openai_key]", "openai_key"),
    (_OPENAI_RE, "[REDACTED:openai_key]", "openai_key"),
    (_GITHUB_RE, "[REDACTED:github_token]", "github_token"),
    (_AWS_RE, "[REDACTED:aws_access_key]", "aws_access_key"),
    (_SLACK_RE, "[REDACTED:slack_token]", "slack_token"),
    (_GOOGLE_RE, "[REDACTED:google_api_key]", "google_api_key"),
    (_STRIPE_RE, "[REDACTED:stripe_key]", "stripe_key"),
    (_JWT_RE, "[REDACTED:jwt]", "jwt"),
    (_ENV_RE, "[REDACTED:env_assignment]", "env_assignment"),
]

KNOWN_KINDS = {kind for _pattern, _repl, kind in _REPLACEMENTS}


def redact_text(text: str) -> tuple[str, dict[str, int]]:
    """Replace secret-shaped substrings. Returns the original string object when unchanged."""
    if not text:
        return text, {}
    updated = text
    counts: dict[str, int] = {}

    def apply(pattern: re.Pattern[str], repl: Callable[[re.Match[str]], str] | str, kind: str) -> None:
        nonlocal updated

        def _repl(match: re.Match[str]) -> str:
            counts[kind] = counts.get(kind, 0) + 1
            if callable(repl):
                return repl(match)
            return repl

        updated = pattern.sub(_repl, updated)

    for pattern, repl, kind in _REPLACEMENTS:
        apply(pattern, repl, kind)
    if updated == text:
        return text, {}
    return updated, counts


def redact_data(value: Any) -> tuple[Any, dict[str, int]]:
    """Redact strings inside JSON-like structures. Preserves object identity when nothing changes."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        counts: dict[str, int] = {}
        new_items = []
        changed = False
        for item in value:
            new_item, item_counts = redact_data(item)
            new_items.append(new_item)
            if new_item is not item:
                changed = True
            for kind, count in item_counts.items():
                counts[kind] = counts.get(kind, 0) + count
        if not changed:
            return value, counts
        return new_items, counts
    if isinstance(value, dict):
        counts = {}
        new_dict = {}
        changed = False
        for key, item in value.items():
            new_item, item_counts = redact_data(item)
            new_dict[key] = new_item
            if new_item is not item:
                changed = True
            for kind, count in item_counts.items():
                counts[kind] = counts.get(kind, 0) + count
        if not changed:
            return value, counts
        return new_dict, counts
    return value, {}


def iter_scan_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != ".paxel-bridge-staging":
            files.append(path)
    return files


def scan_tree(root: Path) -> dict[str, Any]:
    """Count redaction markers and still-present secret patterns. Values are never returned."""
    files: dict[str, dict[str, dict[str, int]]] = {}
    marker_total = 0
    raw_total = 0
    by_kind: dict[str, int] = {}
    for path in iter_scan_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        markers = {
            kind: count
            for kind, count in Counter(MARKER_RE.findall(text)).items()
            if kind in KNOWN_KINDS
        }
        _, raw = redact_text(text)
        if not markers and not raw:
            continue
        rel = str(path.relative_to(root)) if root.is_dir() and path.is_relative_to(root) else path.name
        files[rel] = {"markers": markers, "raw": raw}
        for kind, count in markers.items():
            marker_total += count
            by_kind[kind] = by_kind.get(kind, 0) + count
        for kind, count in raw.items():
            raw_total += count
            by_kind[kind] = by_kind.get(kind, 0) + count
    return {
        "files": files,
        "marker_total": marker_total,
        "raw_total": raw_total,
        "by_kind": by_kind,
    }


def format_scan_report(root: Path, result: dict[str, Any]) -> str:
    lines = [f"Secret scan: {root}"]
    files = result["files"]
    if not files:
        lines.append("No redaction markers and no secret patterns found.")
    else:
        for rel, info in files.items():
            parts: list[str] = []
            for kind, count in sorted(info["markers"].items()):
                parts.append(f"{kind}={count} redacted")
            for kind, count in sorted(info["raw"].items()):
                parts.append(f"{kind}={count} raw")
            lines.append(f"  {rel}: {', '.join(parts)}")
    lines.append(
        f"Markers: {result['marker_total']}  Raw secret patterns: {result['raw_total']}"
    )
    return "\n".join(lines)


def scan_and_print(root: Path) -> dict[str, Any]:
    result = scan_tree(root)
    print(format_scan_report(root, result))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan files for redaction markers and secret patterns.")
    parser.add_argument("--scan", required=True, help="File or directory to scan")
    args = parser.parse_args(argv)
    root = Path(args.scan).expanduser()
    if not root.exists():
        print(f"Scan path not found: {root}", file=sys.stderr)
        return 1
    result = scan_and_print(root)
    if result["marker_total"] or result["raw_total"]:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
