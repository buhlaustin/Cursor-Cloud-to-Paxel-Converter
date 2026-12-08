"""Converter behavior, including the pre-change regression fixture."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from support import ROOT, load_module

converter = load_module("converter", "convert-cloud-agent-transcripts-to-paxel.py")

FIXTURES = ROOT / "tests" / "fixtures"
GIT_REMOTE = "git@github.com:example/widget.git"
NORMALIZED_REMOTE = "https://github.com/example/widget"


def convert_fixture(export: Path, workspace: Path, output: Path, git_remote: str = GIT_REMOTE):
    workspace.mkdir(parents=True, exist_ok=True)
    return converter.convert_exports(export, output, workspace, git_remote)


class RegressionTest(unittest.TestCase):
    def test_object_export_matches_prechange_output(self) -> None:
        workspace = Path(self.id().replace(".", "_") + "_ws")
        # Use a fresh temp directory created by the test harness via mkdtemp-like path.
        import tempfile

        parent = Path(tempfile.mkdtemp(prefix="paxel-reg-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(parent, ignore_errors=True))
        workspace = parent / "widget"
        output = parent / "out"
        manifest = convert_fixture(FIXTURES / "export-object", workspace, output)
        jsonl_path = output / manifest["bucket"] / "bc-fixture-session.jsonl"
        got = jsonl_path.read_text(encoding="utf-8").replace(str(workspace.resolve()), "__WORKSPACE__")
        expected = (FIXTURES / "expected" / "object-session.jsonl").read_text(encoding="utf-8")
        self.assertEqual(got, expected)
        self.assertNotIn("2024-04-01T00:01:39Z", got)
        self.assertEqual(manifest["git_remote"], NORMALIZED_REMOTE)
        self.assertEqual(
            manifest["bucket"],
            f"_cursor_widget_{converter.stable_hash6(str(workspace.resolve()))}",
        )
        meta = json.loads(got.splitlines()[0])["_cursor_meta"]
        self.assertEqual(
            set(meta),
            {"composerId", "workspace", "git_remote", "agent_type", "cloud_agent_name"},
        )
        self.assertEqual(meta["git_remote"], NORMALIZED_REMOTE)
        self.assertEqual(meta["agent_type"], "cursor")
        names = []
        for line in got.splitlines():
            for block in json.loads(line)["message"]["content"] if json.loads(line)["type"] == "assistant" else []:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    names.append(block["name"])
        self.assertEqual(names, ["Read", "Grep", "Glob", "Bash", "Edit"])


class JsonlInputTest(unittest.TestCase):
    def _assert_same_session(self, export: Path, source_suffix: str) -> None:
        import tempfile

        parent = Path(tempfile.mkdtemp(prefix="paxel-jsonl-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(parent, ignore_errors=True))
        workspace = parent / "widget"
        output = parent / "out"
        manifest = convert_fixture(export, workspace, output)
        self.assertEqual(manifest["session_count"], 1)
        jsonl = (output / manifest["bucket"] / "bc-fixture-session.jsonl").read_text(encoding="utf-8")
        jsonl = jsonl.replace(str(workspace.resolve()), "__WORKSPACE__")
        expected_lines = (FIXTURES / "expected" / "object-session.jsonl").read_text(encoding="utf-8").splitlines()
        got_lines = jsonl.splitlines()
        self.assertEqual(len(got_lines), len(expected_lines))
        for got, expected in zip(got_lines, expected_lines):
            got_obj = json.loads(got)
            expected_obj = json.loads(expected)
            got_obj.get("_cursor_meta", {}).pop("cloud_agent_name", None)
            expected_obj.get("_cursor_meta", {}).pop("cloud_agent_name", None)
            self.assertEqual(got_obj, expected_obj)
        self.assertTrue(manifest["sessions"][0]["source_transcript"].endswith(source_suffix))
        self.assertEqual(manifest["git_remote"], NORMALIZED_REMOTE)

    def test_flat_jsonl_without_index(self) -> None:
        self._assert_same_session(FIXTURES / "export-jsonl", "bc-fixture-session.jsonl")

    def test_jsonl_inside_agent_directory(self) -> None:
        self._assert_same_session(
            FIXTURES / "export-jsonl-dir",
            "bc-fixture-session/transcript.jsonl",
        )


class TimestampTest(unittest.TestCase):
    def test_converter_does_not_call_datetime_now(self) -> None:
        source = (ROOT / "convert-cloud-agent-transcripts-to-paxel.py").read_text(encoding="utf-8")
        self.assertNotIn("datetime.now", source)

    def test_missing_user_and_assistant_times_follow_tool(self) -> None:
        import tempfile

        parent = Path(tempfile.mkdtemp(prefix="paxel-ts-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(parent, ignore_errors=True))
        export = parent / "export"
        agent = export / "bc-old-session"
        agent.mkdir(parents=True)
        tool_ms = 1705276800000
        transcript = {
            "messages": [
                {"role": "user", "text": "Start of an older session."},
                {
                    "role": "tool",
                    "tool_call_id": "call_old",
                    "tool_result": {"value": {"output": "ok"}},
                    "started_at_ms": tool_ms,
                },
                {"role": "assistant", "text": "Done."},
            ]
        }
        (agent / "transcript.json").write_text(json.dumps(transcript), encoding="utf-8")
        (export / "index.json").write_text(
            json.dumps(
                {
                    "agents": [
                        {
                            "bcId": "bc-old-session",
                            "name": "Older session",
                            "createdAtMs": 1609459200000,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        output = parent / "out"
        manifest = convert_fixture(export, parent / "widget", output)
        lines = [
            json.loads(line)
            for line in (output / manifest["bucket"] / "bc-old-session.jsonl").read_text().splitlines()
        ]
        expected = converter.ms_to_iso(tool_ms)
        self.assertEqual(expected, "2024-01-15T00:00:00Z")
        self.assertTrue(all(line["timestamp"] == expected for line in lines))

    def test_session_start_when_no_message_has_a_timestamp(self) -> None:
        import tempfile

        parent = Path(tempfile.mkdtemp(prefix="paxel-start-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(parent, ignore_errors=True))
        export = parent / "export" / "bc-start"
        export.mkdir(parents=True)
        (export / "transcript.json").write_text(
            json.dumps({"messages": [{"role": "user", "text": "No clocks here."}]}),
            encoding="utf-8",
        )
        (export.parent / "index.json").write_text(
            json.dumps(
                {
                    "agents": [
                        {
                            "bcId": "bc-start",
                            "name": "Start",
                            "createdAt": "2022-05-01T12:00:00Z",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        output = parent / "out"
        manifest = convert_fixture(export.parent, parent / "widget", output)
        line = json.loads((output / manifest["bucket"] / "bc-start.jsonl").read_text().splitlines()[0])
        self.assertEqual(line["timestamp"], "2022-05-01T12:00:00Z")

    def test_file_mtime_is_the_last_resort(self) -> None:
        import os
        import tempfile

        parent = Path(tempfile.mkdtemp(prefix="paxel-mtime-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(parent, ignore_errors=True))
        export = parent / "export"
        transcript = export / "bc-mtime.jsonl"
        export.mkdir()
        transcript.write_text(json.dumps({"role": "user", "text": "mtime only"}) + "\n", encoding="utf-8")
        stamp = 1577836800  # 2020-01-01T00:00:00Z
        os.utime(transcript, (stamp, stamp))
        output = parent / "out"
        manifest = convert_fixture(export, parent / "widget", output)
        line = json.loads((output / manifest["bucket"] / "bc-mtime.jsonl").read_text().splitlines()[0])
        self.assertEqual(line["timestamp"], "2020-01-01T00:00:00Z")


class ExtraShapeTest(unittest.TestCase):
    def test_assistant_content_array_is_kept_when_text_is_absent(self) -> None:
        lines = converter.convert_transcript(
            {
                "messages": [
                    {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "From an array"}],
                        "started_at_ms": 1711929601000,
                    }
                ]
            },
            composer_id="bc-array",
            workspace="/tmp/widget",
            git_remote=NORMALIZED_REMOTE,
            cloud_agent_name="array",
        )
        self.assertEqual(lines[0]["message"]["content"][0]["text"], "From an array")

    def test_existing_text_field_wins_over_content_array(self) -> None:
        lines = converter.convert_transcript(
            {
                "messages": [
                    {
                        "role": "assistant",
                        "text": "primary",
                        "content": [{"type": "text", "text": "secondary"}],
                        "started_at_ms": 1711929601000,
                    }
                ]
            },
            composer_id="bc-array",
            workspace="/tmp/widget",
            git_remote=NORMALIZED_REMOTE,
            cloud_agent_name="array",
        )
        self.assertEqual(lines[0]["message"]["content"][0]["text"], "primary")

    def test_edit_diff_and_internal_results(self) -> None:
        self.assertEqual(
            converter.extract_tool_result_text({"value": {"diff": "--- a\n+++ b\n"}}),
            "--- a\n+++ b\n",
        )
        self.assertEqual(
            converter.extract_tool_result_text({"value": {"contents": "keep me", "diff": "no"}}),
            "keep me",
        )
        self.assertEqual(
            converter.extract_tool_result_text({"value": {"internal": {"diff": "only internal diff"}}}),
            "only internal diff",
        )
        self.assertEqual(
            converter.extract_tool_result_text({"value": {"internal": True}}),
            "[internal]",
        )


class OutputDirTest(unittest.TestCase):
    def test_refuses_to_wipe_a_non_staging_directory(self) -> None:
        import tempfile

        parent = Path(tempfile.mkdtemp(prefix="paxel-guard-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(parent, ignore_errors=True))
        foreign = parent / "notes"
        foreign.mkdir()
        (foreign / "notes.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(converter.UnsafeOutputDirError):
            converter.clear_output_dir(foreign)
        self.assertEqual((foreign / "notes.txt").read_text(encoding="utf-8"), "keep")

    def test_clears_empty_and_staging_directories(self) -> None:
        import tempfile

        parent = Path(tempfile.mkdtemp(prefix="paxel-guard-ok-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(parent, ignore_errors=True))
        empty = parent / "empty"
        empty.mkdir()
        converter.clear_output_dir(empty)
        self.assertTrue((empty / converter.STAGING_MARKER).is_file())
        bucket = empty / "_cursor_widget_abcdef"
        bucket.mkdir()
        (bucket / "bc-1.jsonl").write_text("{}\n", encoding="utf-8")
        (empty / "_metadata.json").write_text("{}\n", encoding="utf-8")
        (empty / "manifest.json").write_text("{}\n", encoding="utf-8")
        converter.clear_output_dir(empty)
        self.assertFalse(bucket.exists())
        self.assertTrue((empty / converter.STAGING_MARKER).is_file())

    def test_marker_does_not_authorize_unrelated_files(self) -> None:
        import tempfile

        parent = Path(tempfile.mkdtemp(prefix="paxel-guard-marker-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(parent, ignore_errors=True))
        target = parent / "mixed"
        target.mkdir()
        (target / converter.STAGING_MARKER).write_text("paxel-bridge staging\n", encoding="utf-8")
        (target / "secrets.txt").write_text("nope", encoding="utf-8")
        with self.assertRaises(converter.UnsafeOutputDirError):
            converter.clear_output_dir(target)
        self.assertTrue((target / "secrets.txt").is_file())


class GitRemoteTest(unittest.TestCase):
    def test_normalize_strips_userinfo_and_git_suffix(self) -> None:
        self.assertEqual(
            converter.normalize_git_remote("git@github.com:example/widget.git"),
            NORMALIZED_REMOTE,
        )
        self.assertEqual(
            converter.normalize_git_remote("https://github.com/example/widget.git"),
            NORMALIZED_REMOTE,
        )
        self.assertEqual(
            converter.normalize_git_remote(
                "https://x-access-token:ghs_FAKEgithubremote0123456789abcd@github.com/example/widget.git"
            ),
            NORMALIZED_REMOTE,
        )
        self.assertEqual(converter.normalize_git_remote(""), "")


if __name__ == "__main__":
    unittest.main()
