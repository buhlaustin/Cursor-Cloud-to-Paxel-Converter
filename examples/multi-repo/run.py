#!/usr/bin/env python3
"""Clone the repos listed in a JSON config and upload each one through this bridge.

The example config uses placeholders. Copy it, fill in your remotes, and pass
that file. This script has no built-in repository list.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


def die(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def contains_placeholder(value: object) -> bool:
    if isinstance(value, str):
        return "<" in value or ">" in value
    if isinstance(value, dict):
        return any(contains_placeholder(item) for item in value.values())
    if isinstance(value, list):
        return any(contains_placeholder(item) for item in value)
    return False


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)


def ensure_checkout(remote: str, dest: Path, branch: str | None) -> None:
    if not dest.exists():
        cmd = ["git", "clone"]
        if branch:
            cmd.extend(["--branch", branch, "--single-branch"])
        cmd.extend([remote, str(dest)])
        run(cmd)
        return
    if not (dest / ".git").exists():
        die(f"{dest} exists and is not a git checkout")
    run(["git", "-C", str(dest), "fetch", "origin"])
    if branch:
        run(["git", "-C", str(dest), "checkout", branch])
        run(["git", "-C", str(dest), "pull", "--ff-only", "origin", branch])
    else:
        run(["git", "-C", str(dest), "pull", "--ff-only"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload several repos from a JSON config.")
    parser.add_argument("config", help="Path to a repos JSON file (see repos.example.json)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Pass --dry-run to each paxel-upload-with-cloud-agents.sh invocation",
    )
    args = parser.parse_args(argv)

    config_path = Path(args.config).expanduser().resolve()
    if not config_path.is_file():
        die(f"Config not found: {config_path}")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if contains_placeholder(config):
        die(
            "Config still contains <placeholders>. Copy repos.example.json, "
            "replace every <owner>, <repo>, <project>, <branch>, <since>, and <directory>, then re-run."
        )

    converter_dir = Path(__file__).resolve().parents[2]
    uploader = converter_dir / "paxel-upload-with-cloud-agents.sh"
    if not uploader.is_file():
        die(f"Uploader not found: {uploader}")

    clone_root = Path(config.get("clone_root") or ".").expanduser().resolve()
    clone_root.mkdir(parents=True, exist_ok=True)

    export_source = config.get("export_source") or {}
    export_root: Path | None = None
    if export_source.get("path"):
        export_root = Path(export_source["path"]).expanduser().resolve()
        if not export_root.is_dir():
            die(f"Export source path not found: {export_root}")
    elif export_source.get("remote"):
        export_root = clone_root / "export-source"
        ensure_checkout(export_source["remote"], export_root, export_source.get("branch") or None)

    projects = config.get("projects") or []
    if not projects:
        die("Config has no projects")

    for project in projects:
        name = project.get("name") or "project"
        if project.get("path"):
            dest = Path(project["path"]).expanduser().resolve()
        else:
            dest = clone_root / name
        remote = project.get("remote") or ""
        if not dest.exists():
            if not remote:
                die(f"{name} has no path and no remote")
            ensure_checkout(remote, dest, None)
        since = project.get("since") or "2m"
        subpath = project.get("export_subpath") or ""
        if export_root and subpath:
            source = export_root / subpath
            if not source.is_dir():
                die(f"Missing export directory {source}")
            target = dest / "cloud-agent-transcripts-export"
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source, target)
            print(f"Copied {source} -> {target}")
        cmd = ["bash", str(uploader), str(dest), "--since", str(since)]
        if args.dry_run:
            cmd.append("--dry-run")
        run(cmd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
