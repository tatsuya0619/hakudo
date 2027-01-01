import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

import pacing_plot
import pacing_ranges
import pacing_report as report
from cases import ROOT, ROUNDS, Case
from pacing import DIRECT, main_reference

DATA = ROOT / "docs/benchmarks/phase-4/pacing"
HALF = DATA.with_name("pacing-500")


class PacingEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.data = report.read(DATA)

    def test_original_comparison_is_preserved(self):
        initial = DATA.with_name("pacing-initial")
        _, first = report.read(initial)
        self.assertEqual((initial / "ranges.md").read_text(), pacing_ranges.render(initial))
        flagged = {
            (label, case.key, r["rep"])
            for label, runs in first.items()
            for case, rows in runs.items()
            for r in rows
            if report.check_reason(r, case)
        }
        expected = {
            ("even25", case.key, rep)
            for case in first["even25"]
            if case.n == 1
            for rep in range(1, ROUNDS + 1)
        }
        expected.update(("even30", "cut-1000-normal", i) for i in range(1, ROUNDS + 1))
        expected.update({("even5", "mtx2-1-normal", 2), ("even10", "mtx2-1000-normal", 2)})
        self.assertEqual(flagged, expected)
        warm = first["even10"][Case("mtx2", 1000)][1]["Regular"]
        self.assertEqual((warm["WarmMissing"], warm["ReportedDrops"], warm["Missing"]), (3956, 2956, 0))
        for label, runs in first.items():
            for case, rows in runs.items():
                self.assertEqual([r["started"] for r in rows], sorted(r["started"] for r in rows))
                for old, new in zip(rows, self.data[label][case], strict=True):
                    self.assertEqual(
                        (old["rep"], old["case"], old["Writes"]), (new["rep"], new["case"], new["Writes"])
                    )
                    self.assertEqual(old["Regular"]["Missing"], 0)

    def test_issues_and_each_comparison(self):
        expected = {
            ("split", "mtx2-1-normal", 5): "timing",
            ("even15", "mtx2-1000-normal", 1): "warm-up",
            ("even25", DIRECT.key, 1): "timing",
            ("even25", "mtx2-1000-normal", 1): "delivery",
            ("even25", "mtx2-1000-normal", 3): "delivery",
            **{("even30", "cut-1000-normal", rep): "delivery" for rep in (1, 2, 4, 5)},
        }
        issues = {
            (label, case.key, r["rep"]): reason
            for label, runs in self.data.items()
            for case, rows in runs.items()
            for r in rows
            if (reason := report.check_reason(r, case))
        }
        self.assertEqual(issues, expected)
        for label, runs in self.data.items():
            for ref in ("mtx1", "mtx2"):
                if label == "even30" or (ref == "mtx2" and label == "even25"):
                    status = "Delivery criteria unmet"
                elif ref == "mtx2" and label in ("split", "even15"):
                    status = "Inconclusive due to timing or warm-up"
                else:
                    status = "Both goals met"
                self.assertEqual(report.verdict(runs, ref)[0], status, (label, ref))

    def test_independent_receivers_and_frame_counts(self):
        exceptions = {
            ("even25", "mtx2-1000-normal", 1): (98, 20, 3, 37),
            ("even25", "mtx2-1000-normal", 3): (50, 7, 1, 50),
        }
        self.assertEqual(len(self.data), 9)
        for label, runs in self.data.items():
            self.assertEqual(len(runs), 7)
            for case, rows in runs.items():
                self.assertEqual(len(rows), ROUNDS)
                for row in rows:
                    with self.subTest(label=label, case=case.key, rep=row["rep"]):
                        group = row["Regular"]
                        key = label, case.key, row["rep"]
                        missing, incomplete, readers, largest = exceptions.get(key, (0, 0, 0, 0))
                        warm = 102 if key == ("even15", "mtx2-1000-normal", 1) else 0
                        self.assertEqual(group["WarmMissing"], case.n + warm if case.parallelism else 0)
                        self.assertEqual(group["Received"], 4528 * case.n - missing)
                        self.assertEqual(row["CompleteFrames"], 600 * case.n - incomplete)
                        self.assertEqual((group["ReadersMissing"], group["MaxMissing"]), (readers, largest))
                        if case != DIRECT:
                            self.assertEqual(group["ReportedDrops"], missing + warm)
                        self.assertEqual(group["Cuts"], 0)
                        if case == DIRECT:
                            self.assertEqual(group["Gaps"], 3928)
                        if case.server == "cut":
                            self.assertEqual(row["Early"], 0)

    def test_500_viewers_and_separate_direct_control(self):
        _, data = report.read(HALF)
        self.assertEqual(data.keys(), self.data.keys())
        cases = {DIRECT, *(Case(s, 500) for s in ("cut", "mtx1", "mtx2"))}
        issues = {}
        for label, runs in data.items():
            self.assertEqual(set(runs), cases)
            for case, rows in runs.items():
                self.assertEqual(len(rows), ROUNDS)
                for row in rows:
                    if reason := report.check_reason(row, case):
                        issues[(label, case.key, row["rep"])] = reason
                    self.assertEqual(row["Regular"]["Received"], 4528 * case.n)
                    self.assertEqual(row["CompleteFrames"], 600 * case.n)
        self.assertEqual(issues, {("even25", DIRECT.key, rep): "timing" for rep in (1, 2, 4)})

    def test_gate_before_comparing_medians(self):
        base = self.data["frame"]
        self.assertEqual(report.verdict(base, "mtx1")[0], "Both goals met")
        for change, expected in (
            ({"AfterDeadlineBytes": 5_091_334}, "Delivery criteria unmet"),
            ({"SpanErrorP99us": 2001}, "Inconclusive due to timing or warm-up"),
        ):
            runs = copy.deepcopy(base)
            runs[Case("mtx1", 1000)][0].update(change)
            self.assertEqual(report.verdict(runs, "mtx1")[0], expected)
            self.assertEqual(report.verdict(runs, "mtx2")[0], "Both goals met")

    def test_uncertain_if_repeats_overlap(self):
        runs = copy.deepcopy(self.data["frame"])
        ours, theirs = (runs[Case(k, 1000)] for k in ("cut", "mtx1"))
        ours[0]["cpu"] = min(x["cpu"] for x in theirs)
        state, result = report.verdict(runs, "mtx1")
        self.assertIn("inconclusive because the ranges overlap", state)
        self.assertFalse(result["all_four"])

    def copy_comparison(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "main").mkdir()
        shutil.copy(DATA.parent / "main/metadata.json", root / "main")
        return root / "pacing"

    def test_hakudo_results_use_the_matching_main_run(self):
        work = self.copy_comparison()
        work.mkdir()
        for name in ("runs.csv", "direct.csv", "viewers.csv"):
            shutil.copy(DATA / name, work)
        for src, dst in ((DATA, work), (DATA.parent / "main", work.parent / "main")):
            meta = json.loads((src / "metadata.json").read_text())
            del meta["binary_sha256"]["myaku"]
            meta["binary_sha256"]["hakudo"] = "a" * 64
            meta["source_sha256"]["experiments/phase2/go.mod"] = "b" * 64
            (dst / "metadata.json").write_text(json.dumps(meta))
        table = pacing_ranges.render(work)
        self.assertIn("default Hakudo settings", table)
        self.assertNotIn("../../phase-4-pacing.md", table)
        self.assertIn("docs/benchmarks/phase-4-pacing.md", table)
        self.assertIn(">Hakudo</text>", pacing_plot.render(work))
        path = work.parent / "main/metadata.json"
        reference = json.loads(path.read_text())
        previous = main_reference(DATA)
        for field in ("binary_sha256", "source_sha256"):
            path.write_text(json.dumps(reference | {field: previous[field]}))
            with self.subTest(field=field), self.assertRaises(ValueError):
                report.read(work)

    def test_rejects_missing_or_incompatible_main_measurement(self):
        work = self.copy_comparison()
        path = work.parent / "main/metadata.json"
        ref = main_reference(work)
        path.unlink()
        with self.assertRaisesRegex(ValueError, "missing Phase 4"):
            main_reference(work)
        mtx = ref["binary_sha256"]["mediamtx"]
        for field, value in (
            ("binary_sha256", {"unknown": "a" * 64, "mediamtx": mtx}),
            ("binary_sha256", {"hakudo": "a" * 64, "mediamtx": "b" * 64}),
            ("input", ref["input"] | {"normalized_sha256": "b" * 64}),
            ("flags", {}),
            ("rounds", 1),
            ("suite", "smoke"),
        ):
            path.write_text(json.dumps(ref | {field: value}))
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                main_reference(work)

    def test_error_if_missing_or_duplicate_trials(self):
        work = self.copy_comparison()
        work.mkdir()
        for f in ("metadata.json", "runs.csv", "viewers.csv", "direct.csv"):
            shutil.copy(DATA / f, work)
        for name in ("runs.csv", "direct.csv", "viewers.csv"):
            path = work / name
            lines = path.read_text().splitlines()
            for invalid in (lines[:-1], [lines[0], lines[2], *lines[2:]]):
                path.write_text("\n".join(invalid) + "\n")
                with self.subTest(name=name, count=len(invalid)), self.assertRaises(ValueError):
                    report.read(work)
            shutil.copy(DATA / name, path)

    def test_profile_uses_same_binaries_and_inputs(self):
        meta = json.loads((DATA / "metadata.json").read_text())
        profiles = json.loads((DATA / "profiles.json").read_text())
        expected = {
            (label, server)
            for label in ("frame", "even20", "tail20", "even30")
            for server in ("cut", "mtx1", "mtx2")
        }
        for p in profiles:
            expected.remove((p["mode"], p["server"]))
            key = "myaku" if p["server"] == "cut" else "mediamtx"
            self.assertEqual(p["binary_sha256"], meta["binary_sha256"][key])
            self.assertEqual(p["loader_sha256"], meta["loader_sha256"])
            self.assertEqual(p["received"], 4_528_000)
            self.assertEqual(p["completed"], 600_000)
            reference = self.data[p["mode"]][Case(p["server"], 1000)]
            self.assertEqual(p["writes"], reference[0]["Writes"])
        self.assertFalse(expected)

    def test_published_tables_and_points(self):
        for directory in (DATA, HALF):
            with self.subTest(directory=directory):
                self.assertEqual((directory / "ranges.md").read_text(), pacing_ranges.render(directory))
                plot = pacing_plot.render(directory)
                self.assertEqual((directory / "latency.svg").read_text(), plot)
                ElementTree.fromstring(plot)

    def test_published_schedules_are_distinct(self):
        main, half = (json.loads((d / "metadata.json").read_text()) for d in (DATA, HALF))
        reference = main_reference(DATA)
        self.assertEqual(report.check_meta(main, reference), "main")
        self.assertEqual(report.check_meta(half, reference), "500")
        changed = {
            file for file, digest in main["source_sha256"].items() if half["source_sha256"][file] != digest
        }
        self.assertEqual(changed, {"experiments/phase4/pacing.go", "experiments/phase4/pacing.py"})
        with self.assertRaises(ValueError):
            report.check_meta(half | {"suite": "unknown"}, reference)
