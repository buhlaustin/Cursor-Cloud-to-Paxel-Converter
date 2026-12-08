"""Patcher tests. The upstream script is downloaded, not vendored."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
import urllib.request
from pathlib import Path

from support import ROOT, load_module

patcher = load_module("patcher", "patch-paxel-for-cloud-agents.py")
PIN = json.loads((ROOT / "paxel-upstream.json").read_text(encoding="utf-8"))


def download_pinned() -> Path:
    dest = Path(tempfile.gettempdir()) / f"paxel-upload-{PIN['sha256'][:16]}.sh"
    if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == PIN["sha256"]:
        return dest
    request = urllib.request.Request(PIN["url"], headers={"User-Agent": "paxel-bridge-ci"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
    except Exception as exc:  # noqa: BLE001 - surface the download failure
        raise AssertionError(f"Could not download {PIN['url']}: {exc}") from exc
    digest = hashlib.sha256(data).hexdigest()
    if digest != PIN["sha256"]:
        raise unittest.SkipTest(
            "Pinned upload.sh checksum differs; skipping pinned-fixture test. "
            f"pinned {PIN['version']} {PIN['sha256']} found {digest}. "
            "Re-pin paxel-upstream.json after reviewing the new script."
        )
    dest.write_bytes(data)
    return dest


class MarkerTest(unittest.TestCase):
    def test_markers_match_replacements_and_not_anchors(self) -> None:
        self.assertEqual(len(patcher.MARKERS), len(patcher.PATCHES))
        self.assertEqual(len(patcher.PATCHES), 8)
        for (label, old, new), marker in zip(patcher.PATCHES, patcher.MARKERS):
            self.assertIn(marker, new, label)
            self.assertNotIn(marker, old, label)


class CloudStagingLimitationTest(unittest.TestCase):
    def test_cloud_import_returns_before_local_cursor_extraction(self) -> None:
        """Locks the proven patch: cloud staging is not merged with desktop Cursor."""
        cloud = patcher.PATCHES[0][2]
        count_at = cloud.find('if [ "$cloud_count" -gt 0 ]; then')
        return_at = cloud.find("return 0", count_at)
        dependency_at = cloud.find("Dependency check")
        self.assertGreater(count_at, 0)
        self.assertGreater(return_at, count_at)
        self.assertLess(return_at, dependency_at)
        prescan = patcher.PATCHES[4][2]
        self.assertLess(prescan.find("return 0"), prescan.find("jq gates BOTH"))


class NegativePatchTest(unittest.TestCase):
    def test_missing_anchor_names_version_and_does_not_modify_the_file(self) -> None:
        parent = Path(tempfile.mkdtemp(prefix="paxel-patch-neg-"))
        self.addCleanup(lambda: shutil.rmtree(parent, ignore_errors=True))
        script = parent / "upload.sh"
        original = '#!/bin/bash\nPAXEL_SCRIPT_VERSION="9.9.9"\necho unchanged\n'
        script.write_text(original, encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            patcher.patch_upload_script(script)
        message = str(caught.exception)
        self.assertIn("Paxel upload.sh 9.9.9 changed", message)
        self.assertIn(f"patch '{patcher.PATCHES[0][0]}'", message)
        self.assertIn("Nothing was uploaded", message)
        self.assertIn("Please open an issue", message)
        self.assertEqual(script.read_text(encoding="utf-8"), original)
        proc = subprocess.run(
            ["python3", str(ROOT / "patch-paxel-for-cloud-agents.py"), str(script)],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Nothing was uploaded", proc.stderr)


class PinnedUploadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.upstream = download_pinned()
        text = cls.upstream.read_text(encoding="utf-8")
        if f'PAXEL_SCRIPT_VERSION="{PIN["version"]}"' not in text:
            raise unittest.SkipTest(
                "Pinned upload.sh version string differs; skipping pinned-fixture test. "
                f"expected {PIN['version']}."
            )

    def test_eight_patches_apply_parse_and_are_idempotent(self) -> None:
        parent = Path(tempfile.mkdtemp(prefix="paxel-patch-ok-"))
        self.addCleanup(lambda: shutil.rmtree(parent, ignore_errors=True))
        script = parent / "upload.sh"
        shutil.copyfile(self.upstream, script)
        applied = patcher.patch_upload_script(script)
        self.assertEqual(applied, [label for label, _old, _new in patcher.PATCHES])
        proc = subprocess.run(["bash", "-n", str(script)], check=False, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        again = patcher.patch_upload_script(script)
        self.assertEqual(
            again,
            [f"skip (already applied): {label}" for label, _old, _new in patcher.PATCHES],
        )
        proc = subprocess.run(["bash", "-n", str(script)], check=False, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
