"""Incremental merge counts and extra-file exclusion."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from support import load_module

merge = load_module("merge_mod", "merge-cloud-agent-export.py")


def write_export(root: Path, agents: list[tuple[str, str]], extra: bool = False) -> None:
    payload = []
    for bc_id, body in agents:
        payload.append({"bcId": bc_id, "name": bc_id, "createdAt": bc_id})
        agent = root / bc_id
        agent.mkdir(parents=True, exist_ok=True)
        (agent / "transcript.json").write_text(
            json.dumps({"messages": [{"role": "user", "text": body, "started_at_ms": 1711929600000}]}),
            encoding="utf-8",
        )
        if extra:
            (agent / "setup.log").write_text("pod log", encoding="utf-8")
            (agent / "changes.diff").write_text("diff", encoding="utf-8")
    (root / "index.json").write_text(json.dumps({"agents": payload}), encoding="utf-8")


class MergeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.parent = Path(tempfile.mkdtemp(prefix="paxel-merge-"))
        self.source = self.parent / "source"
        self.dest = self.parent / "dest"
        self.source.mkdir()
        self.dest.mkdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.parent, ignore_errors=True)

    def test_incremental_force_and_extra_files(self) -> None:
        write_export(self.source, [("bc-one", "first")], extra=True)
        first = merge.merge_exports(self.source, self.dest)
        self.assertEqual(first["added"], ["bc-one"])
        self.assertEqual(first["updated"], [])
        self.assertFalse((self.dest / "bc-one" / "setup.log").exists())
        self.assertFalse((self.dest / "bc-one" / "changes.diff").exists())
        self.assertIn("first", (self.dest / "bc-one" / "transcript.json").read_text(encoding="utf-8"))

        write_export(
            self.source,
            [("bc-one", "first"), ("bc-two", "second")],
            extra=True,
        )
        second = merge.merge_exports(self.source, self.dest)
        self.assertEqual(second["added"], ["bc-two"])
        self.assertEqual(second["skipped"], ["bc-one"])
        self.assertEqual(second["updated"], [])
        self.assertFalse((self.dest / "bc-two" / "setup.log").exists())

        write_export(self.source, [("bc-one", "replaced")], extra=True)
        forced = merge.merge_exports(self.source, self.dest, force=True)
        self.assertEqual(forced["updated"], ["bc-one"])
        self.assertEqual(forced["added"], [])
        self.assertIn("replaced", (self.dest / "bc-one" / "transcript.json").read_text(encoding="utf-8"))
        self.assertFalse((self.dest / "bc-one" / "setup.log").exists())

        copied = merge.merge_exports(
            self.source,
            self.dest,
            force=True,
            include_extra_files=True,
        )
        self.assertEqual(copied["updated"], ["bc-one"])
        self.assertEqual((self.dest / "bc-one" / "setup.log").read_text(encoding="utf-8"), "pod log")


if __name__ == "__main__":
    unittest.main()
