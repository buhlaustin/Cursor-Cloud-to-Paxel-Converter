"""Fake secrets must not survive conversion or show up in scan output."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from support import ROOT, load_module

converter = load_module("converter_redact", "convert-cloud-agent-transcripts-to-paxel.py")
redact = load_module("redact_mod", "redact.py")

FIXTURE = ROOT / "tests" / "fixtures" / "export-secrets"
ABSENT = json.loads((FIXTURE / "expected-absent.json").read_text(encoding="utf-8"))


class RedactionTest(unittest.TestCase):
    def test_fake_secrets_do_not_survive_staging(self) -> None:
        parent = Path(tempfile.mkdtemp(prefix="paxel-secrets-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(parent, ignore_errors=True))
        workspace = parent / "widget"
        workspace.mkdir()
        output = parent / "out"
        manifest = converter.convert_exports(FIXTURE, output, workspace, ABSENT["remote"])
        blob = "\n".join(path.read_text(encoding="utf-8") for path in output.rglob("*") if path.is_file())
        for value in ABSENT["values"]:
            self.assertNotIn(value, blob, value)
        self.assertNotIn("x-access-token", blob)
        self.assertNotIn("ghs_FAKEgithubremote0123456789abcd", blob)
        self.assertEqual(manifest["git_remote"], "https://github.com/example/widget")
        metadata = json.loads((output / "_metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(
            metadata["directories"][manifest["bucket"]]["git_remote"],
            "https://github.com/example/widget",
        )
        for kind in ABSENT["kinds"]:
            self.assertIn(f"[REDACTED:{kind}]", blob)
        report = redact.format_scan_report(output, redact.scan_tree(output))
        for value in ABSENT["values"]:
            self.assertNotIn(value, report)
        result = redact.scan_tree(output)
        self.assertGreater(result["marker_total"], 0)
        self.assertEqual(result["raw_total"], 0)

    def test_export_scan_reports_kinds_without_values(self) -> None:
        result = redact.scan_tree(FIXTURE)
        report = redact.format_scan_report(FIXTURE, result)
        self.assertGreater(result["raw_total"], 0)
        for value in ABSENT["values"]:
            self.assertNotIn(value, report)
        for kind in ABSENT["kinds"]:
            self.assertIn(kind, report)


if __name__ == "__main__":
    unittest.main()
