import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from cases import ROOT, Case, order
from results import assess, delivered, mixed, quality, read, rejoined
from sessions import mediamtx, viewer_ports


def trial():
    return {
        "Regular": {
            "Readers": 1,
            "Received": 1000,
            "BeforeResumeBytes": 900,
            "LastFourBytes": 99,
            "P99us": 2000,
            "Missing": 0,
            "Cuts": 0,
            "Duplicate": 0,
            "Reordered": 0,
            "Timeouts": 0,
            "OtherFailures": 0,
            "ShortSends": 0,
            "ReportedDrops": 0,
            "SkippedFrames": 0,
        },
        "InputBytes": 1000,
        "SendLagMaxUs": 5000,
        "max_gap_ms": 100,
        "load_cpu": 70,
        "host_pct": 35,
        "Affected": {"Received": 50, "Expected": 100, "Cuts": 1},
        "peak": 1000,
        "rss": 900,
        "cpu": 100,
    }


class Comparison(unittest.TestCase):
    def test_order_and_pairs(self):
        plan = list(order("main", 2))
        first, second = plan[:44], plan[44:]
        self.assertEqual(len({c for _, c in first}), 44)
        self.assertEqual([c for _, c in first], [c for _, c in reversed(second)])
        self.assertEqual(first[0][1], Case("mtx1", 1))
        self.assertIn((1, Case("resume", 1000, "stop", True)), first)

    def test_socket_buffer_is_a_separate_comparison(self):
        self.assertFalse(any(c.server.startswith("snd") for _, c in order("main", 1)))
        self.assertEqual(len(list(order("buffer", 5))), 50)
        self.assertEqual(Case("snd256", 1000, "slow").flags, ["--resync", "1", "--send-buffer", "262144"])
        self.assertEqual(Case("resume", 1000, "slow").flags, ["--resync", "1"])

    def test_csv_with_duplicate_trial_or_group_is_not_comparable(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "input"
        shutil.copytree(ROOT / "docs/benchmarks/phase-4/input", path)
        self.assertEqual(len(read(path)), 2)
        for filename, error in (("runs.csv", "out-of-order"), ("viewers.csv", "duplicate group")):
            file = path / filename
            original = file.read_text()
            lines = original.splitlines()
            lines[2] = lines[1]
            file.write_text("\n".join(lines) + "\n")
            with self.assertRaisesRegex(ValueError, error):
                read(path)
            file.write_text(original)

    def test_regular_delivery_before_drain_and_sampling(self):
        row = trial()
        self.assertTrue(delivered(row))
        self.assertTrue(quality(row))
        for key in ("Missing", "Cuts", "Duplicate", "Reordered", "ShortSends", "Timeouts", "ReportedDrops"):
            with self.subTest(key=key):
                self.assertFalse(delivered(row | {"Regular": row["Regular"] | {key: 1}}))
        row["Regular"]["LastFourBytes"] -= 1
        self.assertFalse(delivered(row))
        self.assertFalse(quality(row | {"SendLagMaxUs": 34000}))
        self.assertFalse(quality(row | {"host_pct": 80}))

    def test_growth_and_peak_must_win_in_the_same_pairs(self):
        runs = {Case(s, n): [trial() for _ in range(5)] for n in (1, 1000) for s in ("cut", "mtx2")}
        for s in ("cut", "mtx2"):
            for r in runs[Case(s, 1)]:
                r["rss"] = 100
        rows = runs[Case("cut", 1000)]
        for r in rows:
            r.update(peak=800, rss=740, cpu=110)
            r["Regular"]["P99us"] = 2200
        result = assess(runs, "cut", "mtx2")
        self.assertTrue(result["target"])
        self.assertFalse(result["all_four"])
        rows[0]["peak"] = 1100
        self.assertTrue(assess(runs, "cut", "mtx2")["target"])
        rows[1].update(peak=950, rss=925)
        result = assess(runs, "cut", "mtx2")
        self.assertEqual(result["paired"], 3)
        self.assertFalse(result["target"])

    def test_affected_rate_and_cuts_include_disconnections(self):
        ref = [trial(), trial()]
        ours = copy.deepcopy(ref)
        with self.assertRaisesRegex(ValueError, "unequal"):
            mixed(ours, ref[:1])
        ours[0]["Affected"]["Received"] = 48
        self.assertTrue(mixed(ours, ref)["passed"])
        ours[0]["Affected"]["Received"] -= 1
        self.assertFalse(mixed(ours, ref)["passed"])
        ours[0]["Affected"].update(Received=100, Cuts=2)
        self.assertFalse(mixed(ours, ref)["passed"])

    def test_pre_idr_loss_cannot_hide_post_idr_loss(self):
        r = trial()
        g = r["Affected"]
        g.update(
            Excluded=10,
            Missing=5,
            Cuts=0,
            IDRExpected=80,
            IDRMissing=0,
            FirstUs=700,
            IDRUs=750,
            WaitMissing=5,
            WaitExpected=5,
            Timeouts=0,
            OtherFailures=0,
            ReportedDrops=0,
            SkippedFrames=0,
        )
        self.assertTrue(rejoined(r, wait_for_idr=True))
        g.update(WaitExpected=6)
        self.assertTrue(rejoined(r, wait_for_idr=False))
        self.assertFalse(rejoined(r, wait_for_idr=True))
        for key, value in (("IDRMissing", 1), ("Cuts", 1), ("FirstUs", 0), ("WaitMissing", 4), ("IDRUs", 0)):
            with self.subTest(key=key):
                row = r | {"Affected": g | {key: value}}
                self.assertFalse(rejoined(row, wait_for_idr=False))

    def test_timeouts_and_drops_belong_to_the_right_session(self):
        text = """[session 00000001] created by 127.0.0.1:1234
[session 00000001] is reading from path 'live', with TCP, 1 track (H264)
[session 00000001] reader is too slow, discarding 6 frames
[session 00000001] destroyed: write tcp 127.0.0.1:3456->127.0.0.1:1234: i/o timeout"""
        counts = {"Affected": {"Timeouts": 0, "ReportedDrops": 0}}
        mediamtx(text, {1234: "Affected"}, counts)
        self.assertEqual(counts["Affected"], {"Timeouts": 1, "ReportedDrops": 6})
        with self.assertRaisesRegex(ValueError, "unclassified"):
            mediamtx(text.replace("->127.0.0.1:1234", "->127.0.0.1:9999"), {1234: "Affected"}, counts)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            mediamtx(text, {1234: "Affected", 9999: "Regular"}, counts)

    def test_ports_do_not_identify_two_connections(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        rows = [{"Reader": i, "LocalPort": 50123, "Group": "Regular", "Role": "normal"} for i in range(2)]
        (path / "sessions.json").write_text(json.dumps(rows))
        with self.assertRaisesRegex(ValueError, "ambiguous viewer"):
            viewer_ports(Case("cut", 2), path)
