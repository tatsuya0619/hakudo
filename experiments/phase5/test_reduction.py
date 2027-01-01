import json
import tempfile
import unittest
from pathlib import Path

from drops import summarize
from evidence import SECOND, STEP, after_load, group_counts, pictures

from experiments.phase4.cases import Case


class ReductionTests(unittest.TestCase):
    def test_warning_counts_exclude_impaired_viewers(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        case = Case("mtx2", 20, "slow")
        sessions = [
            {
                "Reader": i,
                "LocalPort": 10000 + i,
                "Role": "normal" if i else "slow",
                "Group": "Regular" if i else "Affected",
            }
            for i in range(case.n)
        ]
        (path / "sessions.json").write_text(json.dumps(sessions))
        (path / "server.log").write_text(
            "[session aa] created by 127.0.0.1:10000\n"
            "[session bb] created by 127.0.0.1:10001\n"
            "2026/12/31 01:02:03 WAR [RTSP] [session aa] reader is too slow, discarding 9 frames\n"
            "2026/12/31 01:02:03 WAR [RTSP] [session bb] reader is too slow, discarding 1 frame\n"
        )
        regular = {"ReportedDrops": 1, "WarmMissing": 20, "Missing": 0}
        row = {"started": "2026-12-31T01:02:00+0000", "rep": 1, "Regular": regular}
        summary = summarize(case, path, row)
        self.assertEqual(
            summary["by_second_jst"], {"2026/12/31 10:02:03": {"messages": 1, "reported_drops": 1}}
        )
        self.assertEqual(summary["last_warning_within_seconds_of_start"], 4)
        regular["ReportedDrops"] += 1
        with self.assertRaisesRegex(ValueError, "does not match"):
            summarize(case, path, row)

    def test_decode_deadline_excludes_the_intentional_pause(self):
        old = {"Reader": 4, "PauseNS": SECOND, "ClosedNS": 17 * SECOND}
        new = {
            "Reader": 4,
            "Round": 1,
            "StartNS": 17 * SECOND + STEP,
            "PlayNS": 17 * SECOND + 2 * STEP,
            "FirstIDR": 0,
            "RequiredIDR": 0,
            "Picture": "digest",
            "DecodeNS": 18 * SECOND + STEP,
            "ClosedNS": 19 * SECOND,
        }
        for mode in ("churn", "slow", "stop"):
            (result,) = pictures(mode, [old], [new], [18 * SECOND])
            self.assertEqual(result["elapsed_ns"], SECOND)
            self.assertEqual(result["idr_wait_ns"], SECOND - STEP)
            total = SECOND + STEP if mode == "churn" else 17 * SECOND + STEP
            self.assertEqual(result["interruption_ns"], total)

    def test_fd_may_return_on_the_sample_after_idle(self):
        trial = {
            "seconds": 1,
            "initial_fds": 6,
            "final_fds": 6,
            "idle_start_ns": SECOND + 3 * STEP,
            "idle_seconds": 2,
            "initial_rss": 1,
            "final_rss": 1,
            "republish": {},
        }
        samples = [
            {"ns": i * STEP, "rss": 1, "active": int(i < 13), "fds": 7 if i < 14 else 6, "released": i >= 13}
            for i in range(34)
            if i not in (11, 12)
        ]
        data = {"BeginNS": 1, "EndNS": 1 + SECOND}
        result = after_load(samples, data, trial)
        self.assertEqual(result["restored_ns"], 4 * STEP)
        self.assertEqual(result["drift"], 0)
        self.assertEqual(result["max_poll_ns"], 3 * STEP)
        samples[-2]["fds"] += 1
        self.assertEqual(after_load(samples, data, trial)["drift"], 1)

    def test_unread_packets_at_intentional_disconnect_are_accounted_separately(self):
        close = {
            "reason": "queue_timeout",
            "rtp": "51",
            "rtcp_in": "0",
            "pending": "1",
            "skipped": "0",
            "resumes": "0",
        }
        session = {
            "log": close,
            "Cut": True,
            "PauseNS": 1,
            "Timeout": False,
            "Received": 50,
            "Duplicate": 0,
            "Reordered": 0,
            "Reports": 0,
        }
        result = group_counts([session])
        self.assertEqual(result["unread_on_pause"], 1)
        self.assertEqual(result["send_mismatch"], 0)
        session["PauseNS"] = 0
        self.assertEqual(group_counts([session])["send_mismatch"], 1)
