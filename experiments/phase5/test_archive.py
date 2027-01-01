import json
import tempfile
import unittest
from pathlib import Path

import comparison
from criteria import HERE, MODES, SECOND, assess, packets, read
from latency import render

ARCHIVE = HERE / "phase-5"


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.record, self.tables = read(ARCHIVE)
        self.steady = self.record["trials"]["steady"]

    def test_recorded_outcomes_and_chart(self):
        decisions = assess(self.record, self.tables)
        self.assertEqual({k: v.state() for k, v in decisions.items()}, dict.fromkeys(MODES, "pass"))
        self.assertEqual(render(ARCHIVE), (ARCHIVE / "latency.svg").read_text())

    def test_incomplete_csv_is_not_counted(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            (path / "results.json").write_bytes((ARCHIVE / "results.json").read_bytes())
            (path / "windows.csv").write_bytes((ARCHIVE / "windows.csv").read_bytes()[:-5])
            with self.assertRaisesRegex(ValueError, "windows"):
                read(path)

    def test_release_and_growth_thresholds_are_inclusive(self):
        self.steady["recovery"]["restored_ns"] = 5 * SECOND
        self.steady["rss_last"]["median"] = self.steady["rss_first"]["median"] + (2 << 20)

        def verdict():
            return assess(self.record, self.tables)["steady"].state()

        self.assertEqual(verdict(), "pass")
        for key, field in (("recovery", "restored_ns"), ("rss_last", "median"), ("idle", "refs")):
            with self.subTest(field=field):
                self.steady[key][field] += 1
                self.assertEqual(verdict(), "fail")
                self.steady[key][field] -= 1
        self.steady["missing_load_samples"] = 1
        self.assertEqual(verdict(), "inconclusive")

    def test_same_executable_and_video_across_runs(self):
        meta = self.record["metadata"]
        reuse = json.loads((ARCHIVE / "reuse.json").read_text())
        distribution = json.loads((ARCHIVE / "distribution.json").read_text())
        reference = json.loads((ARCHIVE / "comparison/metadata.json").read_text())
        regression = json.loads((ARCHIVE / "regression/load.json").read_text())
        binary = meta["binary_sha256"]
        self.assertEqual(distribution["binary"]["sha256"], binary)
        self.assertEqual(reference["binary_sha256"]["myaku"], binary)
        self.assertEqual(regression["binary_sha256"], binary)
        self.assertEqual(reuse["binary_sha256"], binary)
        self.assertEqual(reuse["loader_sha256"], meta["loader_sha256"])
        self.assertEqual(regression["loader_sha256"], reference["loader_sha256"])
        for sha in (
            reuse["input_sha256"],
            regression["input_sha256"],
            reference["input"]["normalized_sha256"],
        ):
            self.assertEqual(sha, meta["input"]["normalized_sha256"])
        self.assertEqual([c["cycle"] for c in reuse["cycles"]], list(range(1, 11)))
        for row in reuse["cycles"]:
            self.assertEqual(row["fds"], reuse["initial_fds"])
            self.assertEqual(row["packets_each"], packets(self.record["rtp_by_second"], 68))
            for key in ("stream", "bytes"):
                self.assertEqual(row[key], self.steady["ready"][key])

    def test_comparison_tables_include_all_trials(self):
        self.assertEqual(comparison.render(ARCHIVE), (ARCHIVE / "ranges.md").read_text())
