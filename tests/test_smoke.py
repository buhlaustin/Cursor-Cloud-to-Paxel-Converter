"""Shell entry points: dry-run, unconfirmed redaction, and export commit guard."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import ROOT

UPLOAD = ROOT / "paxel-upload-with-cloud-agents.sh"
REFRESH = ROOT / "refresh-repo-export.sh"
EXAMPLE = ROOT / "examples" / "multi-repo" / "run.py"
OBJECT_EXPORT = ROOT / "tests" / "fixtures" / "export-object"


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(
        cmd,
        cwd=cwd,
        env=merged,
        check=False,
        capture_output=True,
        text=True,
    )


class ExampleConfigTest(unittest.TestCase):
    def test_example_config_refuses_placeholders(self) -> None:
        proc = run(["python3", str(EXAMPLE), str(ROOT / "examples" / "multi-repo" / "repos.example.json")])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("placeholders", proc.stderr)


class DryRunTest(unittest.TestCase):
    def test_dry_run_converts_patches_and_does_not_upload(self) -> None:
        parent = Path(tempfile.mkdtemp(prefix="paxel-dry-"))
        self.addCleanup(lambda: shutil.rmtree(parent, ignore_errors=True))
        project = parent / "project"
        project.mkdir()
        output = parent / "staging"
        env = {
            "EXPORT_DIR": str(OBJECT_EXPORT),
            "PAXEL_CLOUD_AGENT_CURSOR_DIR": str(output),
        }
        proc = run(["bash", str(UPLOAD), str(project), "--dry-run", "--since", "2m"], env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        combined = proc.stdout + proc.stderr
        self.assertIn("Secret scan:", combined)
        self.assertIn("matches pin", combined)
        self.assertIn("bash -n: ok", combined)
        self.assertIn("Dry run complete", combined)
        self.assertIn("Nothing was uploaded", combined)
        self.assertIn("collect_cursor_sessions cloud staging import", combined)
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        self.assertGreater(manifest["session_count"], 0)
        self.assertTrue(list(output.glob("_cursor_*/*.jsonl")))


class UnconfirmedRedactionTest(unittest.TestCase):
    def test_noninteractive_upload_stops_when_redactions_need_confirmation(self) -> None:
        parent = Path(tempfile.mkdtemp(prefix="paxel-confirm-"))
        self.addCleanup(lambda: shutil.rmtree(parent, ignore_errors=True))
        export = parent / "export" / "bc-secret"
        export.mkdir(parents=True)
        (export / "transcript.json").write_text(
            json.dumps(
                {
                    "messages": [
                        {
                            "role": "user",
                            "text": "token sk-proj-FAKEprojkey0123456789abcdef",
                            "started_at_ms": 1711929600000,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (export.parent / "index.json").write_text(
            json.dumps({"agents": [{"bcId": "bc-secret", "name": "secret"}]}),
            encoding="utf-8",
        )
        project = parent / "project"
        project.mkdir()
        output = parent / "staging"
        env = {
            "EXPORT_DIR": str(export.parent),
            "PAXEL_CLOUD_AGENT_CURSOR_DIR": str(output),
        }
        env["PAXEL_BRIDGE_ASSUME_REDACTED"] = ""
        proc = run(["bash", str(UPLOAD), str(project), "--since", "2m"], env=env)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        combined = proc.stdout + proc.stderr
        self.assertIn("Nothing was uploaded", combined)
        self.assertIn("PAXEL_BRIDGE_ASSUME_REDACTED", combined)
        self.assertNotIn("sk-proj-FAKEprojkey0123456789abcdef", combined)


class ExportCommitTest(unittest.TestCase):
    def _repo_with_export(self) -> Path:
        parent = Path(tempfile.mkdtemp(prefix="paxel-commit-"))
        self.addCleanup(lambda: shutil.rmtree(parent, ignore_errors=True))
        export = parent / "cloud-agent-transcripts-export" / "bc-one"
        export.mkdir(parents=True)
        (export / "transcript.json").write_text(
            json.dumps({"messages": [{"role": "user", "text": "hello", "started_at_ms": 1}]}),
            encoding="utf-8",
        )
        (export.parent / "index.json").write_text(
            json.dumps({"agents": [{"bcId": "bc-one", "name": "one"}]}),
            encoding="utf-8",
        )
        run(["git", "init", "-b", "main"], cwd=parent)
        return parent

    def test_commit_requires_explicit_flag(self) -> None:
        repo = self._repo_with_export()
        proc = run(["bash", str(REFRESH), str(repo)])
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("i-understand-exports-may-contain-secrets", proc.stderr)
        self.assertIn("Secret scan:", proc.stdout)
        log = run(["git", "log", "--oneline"], cwd=repo)
        self.assertNotEqual(log.returncode, 0)

    def test_commit_with_flag_creates_a_commit(self) -> None:
        repo = self._repo_with_export()
        env = {
            "GIT_AUTHOR_NAME": "Bridge Test",
            "GIT_AUTHOR_EMAIL": "bridge-test@example.com",
            "GIT_COMMITTER_NAME": "Bridge Test",
            "GIT_COMMITTER_EMAIL": "bridge-test@example.com",
        }
        proc = run(
            ["bash", str(REFRESH), str(repo), "--i-understand-exports-may-contain-secrets"],
            env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("Secret scan:", proc.stdout)
        log = run(["git", "log", "--oneline"], cwd=repo)
        self.assertEqual(log.returncode, 0, log.stderr)
        self.assertIn("refresh cloud agent transcript export", log.stdout)
        mode = (repo / "cloud-agent-transcripts-export.zip").stat().st_mode
        self.assertTrue(stat.S_ISREG(mode))


if __name__ == "__main__":
    unittest.main()
