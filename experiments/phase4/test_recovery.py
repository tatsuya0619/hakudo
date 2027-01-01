import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import recovery
from recovery_report import background_ok, by_trial, planned_ok, validate


class Recovery(unittest.TestCase):
    def setUp(self):
        self.sent = [i / recovery.FPS for i in range(recovery.FRAMES)]

    def test_received_backlog_must_not_count_as_recovery(self):
        pictures = [(20.02, None), (20.15, 555), (20.21, 600), (20.36, 607)]
        row = recovery.evaluate(self.sent, pictures, 20.01, 26)
        self.assertEqual((row["first_eligible"], row["first"], row["latest"]), (601, 607, 610))
        self.assertAlmostEqual(row["recovery_ms"], 350)
        self.assertEqual(row["lag_ms"], 100)
        self.assertEqual(row["stale"], 2)
        self.assertFalse(row["continuous_to_end"])
        row = recovery.evaluate(self.sent, [(26.01, 719)], 20, 26)
        self.assertEqual((row["fresh"], row["first"], row["recovery_ms"]), (0, -1, -1))

    def test_late_first_decoder_flush_after_cut_is_excluded(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        at = {
            "pause": 4.0,
            "rcvbuf": 65536,
            "resume": 20.0,
            "disconnected": 20.01,
            "retry": 20.11,
            "play": 20.13,
        }
        first = [(0.2, "start"), (20.16, "late")]
        second = [(22.04, "fresh")]
        initial = recovery.Capture(b"", received=[1, 2, 3390], decoded=first)
        again = recovery.Capture(b"", decoded=second)
        result = (at, "cut", "end", [], initial, again, True)
        index = {"start": 0, "late": 600, "fresh": 660}
        row = recovery.summarize(path, result, index, [], self.sent, 0.0)
        self.assertEqual((row["max_gap"], row["fresh_on_original"]), (3387, 0))
        self.assertAlmostEqual(row["recovery_ms"], 2040)
        self.assertAlmostEqual(row["retry_ms"], 1930)
        validate(row | {"mode": "slow"})
        with self.assertRaisesRegex(ValueError, "early retry"):
            validate(row | {"mode": "slow", "retry_s": 20.05})
        first[1] = (20.005, "late")
        row = recovery.summarize(path, result, index, [], self.sent, 0.0)
        self.assertEqual((row["first"], row["fresh_on_original"]), (600, 1))

    def test_replay_cannot_supply_live_time_or_lag(self):
        row = recovery.evaluate(self.sent, [(70.0, 105), (80.0, 600)], 20, 26, False)
        self.assertEqual((row["first"], row["fresh"], row["lag_ms"], row["recovery_ms"]), (600, 1, -1, -1))
        row.update(
            mode="stop",
            first_end="end",
            retry_end="none",
            pause_s=4,
            pause_rcvbuf=65536,
            max_gap=0,
            bad_cseq=0,
            decoder_errors=0,
            fresh_on_original=1,
            resume_s=20,
            retry_ms=-1,
            decoded=2,
            unmatched=0,
            retry_unmatched=0,
            live=0,
        )
        validate(row)
        with self.assertRaisesRegex(ValueError, "window"):
            validate(row, resume_after=20.5)
        with self.assertRaisesRegex(ValueError, "no session"):
            validate(row | {"fresh_on_original": 0})
        with self.assertRaisesRegex(ValueError, "offline"):
            validate(row | {"recovery_ms": 1})

    def test_background_viewer_counters(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        recovery.build_viewers(work)
        shutil.copy(recovery.HERE / "viewers_test.go", work)
        files = sorted(path.name for path in work.glob("*.go"))
        subprocess.run(["go", "test", "-race", "-count=1", *files], cwd=work, check=True)

    def test_background_loss_is_reported_separately_from_decoding(self):
        regular = {
            "Received": 4301600,
            "WarmMissing": 950,
            "Incomplete": 0,
            "MaxMissing": 0,
            "Cuts": 0,
            "Duplicates": 0,
            "Reordered": 0,
            "LateStarts": 0,
        }
        trial = {"mode": "slow", "regular": 4301600, "server": "mtx2", "background": regular}
        self.assertTrue(background_ok(trial))
        for name in ("LateStarts", "Cuts", "Duplicates", "Reordered", "WarmMissing"):
            self.assertFalse(background_ok(trial | {"background": regular | {name: 1}}))
        missing = regular | {"Received": 4301599, "Incomplete": 1, "MaxMissing": 1}
        self.assertFalse(background_ok(trial | {"regular": 4301599, "background": missing}))
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            background_ok(trial | {"background": missing})

    def test_timing_uses_the_median_of_each_successful_live_sample(self):
        samples = [
            {"rep": rep, "live": live, "ms": ms}
            for rep, live, ms in [(1, 1, 20), (1, 0, 25), (1, 1, 40), (2, 1, -1), (3, 1, 90)]
        ]
        self.assertEqual(by_trial(samples, "ms"), [30, 90])

    def test_no_data_across_resume_includes_the_wait(self):
        peer = SimpleNamespace(file=io.BytesIO(), socket=SimpleNamespace(settimeout=lambda _: None))
        timing = {"pause": 4}
        with patch.object(recovery, "clock", side_effect=[19.8, 19.8, 19.8, 21.0]):
            self.assertEqual(recovery.receive(peer, None, [], 0, "slow", timing, []), "cut")
        self.assertEqual(timing["resume"], 20)

    def test_later_read_resumption_uses_the_requested_time(self):
        peer = SimpleNamespace(file=io.BytesIO(), socket=SimpleNamespace(settimeout=lambda _: None))
        timing = {"pause": 4}
        with patch.object(recovery, "clock", side_effect=[20.25, 20.25, 20.25, 21.0]):
            recovery.receive(peer, None, [], 0, "stop", timing, [], resume_after=20.5)
        self.assertEqual(timing["resume"], 20.5)

    def test_packet_completed_after_cutoff_never_reaches_replay(self):
        peer = SimpleNamespace(
            file=io.BytesIO(b"$\x00\x00\x02ab"), socket=SimpleNamespace(settimeout=lambda _: None)
        )
        received = []
        with patch.object(recovery, "clock", side_effect=[25.9, 25.9, 26.0001]):
            status = recovery.receive(peer, None, [], 0, "normal", {}, received)
        self.assertEqual((status, received), ("deadline", []))

    def test_planned_requires_the_whole_sequence_from_the_first_idr(self):
        row = {
            "retry_end": "end",
            "decoder_errors": 0,
            "idr_missing": 0,
            "first": 240,
            "planned_idr": 240,
            "continuous_to_end": 1,
        }
        self.assertTrue(planned_ok(row))
        for k, v in (("first", 300), ("idr_missing", 1), ("retry_end", "cut"), ("continuous_to_end", 0)):
            self.assertFalse(planned_ok(row | {k: v}))
