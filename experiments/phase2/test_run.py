import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import paired
import run
import scale


class LoaderBuild(unittest.TestCase):
    def test_loader_omits_local_paths_and_git_metadata(self):
        with tempfile.TemporaryDirectory() as work:
            binary = Path(work) / "load"
            run.build_go(run.HERE, binary)
            info = json.loads(subprocess.check_output(["go", "version", "-m", "-json", binary]))
        settings = {entry["Key"]: entry["Value"] for entry in info["Settings"]}
        self.assertEqual(settings["-trimpath"], "true")
        self.assertFalse(any(key.startswith("vcs") for key in settings))


class ServerLog(unittest.TestCase):
    def test_drops(self):
        text = (
            "WAR [RTSP] reader is too slow, discarding 1 frame\n"
            "WAR [RTSP] reader is too slow, discarding 235 frames\n"
        )
        self.assertEqual(run.reported_drops(text), 236)
        self.assertEqual(run.reported_drops("INFO started"), 0)
        with self.assertRaises(ValueError):
            run.reported_drops(text + "reader is too slow, log format changed")


class Scale(unittest.TestCase):
    def test_settings(self):
        standard = run.CASES["mtx2-q64-normal"]
        self.assertEqual(scale.CASES["mtx2-q64-1000"], standard)
        for n in (1, 10, 100, 250, 500, 1000):
            self.assertEqual(scale.CASES[f"mtx2-q64-{n}"], (n, "normal", 64, 10, 2, 14))
        self.assertEqual(scale.CASES["mtx1-q64-1000"], (1000, "normal", 64, 10, 1, 14))

    def test_pairs_differ_only_by_server_concurrency(self):
        cases = iter(paired.CASES.values())
        for n, mode in [(1, "normal"), (1000, "normal"), (1000, "slow"), (1000, "stop")]:
            self.assertEqual(next(cases), (n, mode, 64, 10, 1, 14))
            self.assertEqual(next(cases), (n, mode, 64, 10, 2, 14))
        self.assertIsNone(next(cases, None))
