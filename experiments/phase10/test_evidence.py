"""Recompute the pull playback checks from decoded flash and tone offsets."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "experiments"))
from phase10.playback import decoded
from sync_markers import FPS, MAX_OFFSET_MS, summarize_offsets


class PlaybackEvidence(unittest.TestCase):
    def test_audio_intervals_survive_a_separate_video_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "video.log").write_text("frame:0 pts:0 pts_time:0\nlavfi.signalstats.YAVG=235\n")
            (path / "audio.log").write_text(
                "frame:0 pts:NOPTS pts_time:NOPTS\n"
                "frame:1 pts:500621 pts_time:10.429604\n"
                "frame:2 pts:501645 pts_time:10.450938\n"
                "frame:3 pts:481017 pts_time:10.021187\n"
            )
            (path / "ffmpeg.log").write_text("non monotonically increasing dts to muxer in stream 1\n")
            result = decoded(path, 24, "ffmpeg")
            self.assertEqual(result["audio_step_counts_us"], {-429751: 1, 21334: 1})
            self.assertEqual(result["dts_warnings"], 1)
            self.assertIn("video frame count", result["error"])
            self.assertEqual(result["audio_interval_us"], {"min": -429751, "max": 21334, "non_increasing": 1})

    def test_missing_or_malformed_audio_cannot_hide_the_original_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "video.log").write_text("")
            for timestamp in (None, "nan", "invalid"):
                with self.subTest(timestamp=timestamp):
                    if timestamp is not None:
                        (path / "audio.log").write_text(
                            f"frame:0 pts:0 pts_time:0\nframe:1 pts:1024 pts_time:{timestamp}\n"
                        )
                    result = decoded(path, 24, "ffmpeg")
                    self.assertIn("video frame count", result["error"])
                    self.assertNotIn("audio_interval_us", result)

    def test_recorded_playback(self):
        records = json.loads((ROOT / "docs/benchmarks/phase-10-pull.json").read_text())
        self.assertEqual(set(records), {
            "hakudo_rtsp", "hakudo_rtsps", "hakudo_rtsps_long", "mediamtx_direct", "mediamtx_relay",
        })
        for name, row in records.items():
            with self.subTest(name=name):
                self.assertNotIn("error", row)
                self.check_playback(row, row["seconds"])

    def check_playback(self, row, duration):
        self.assertEqual(row["video_frames"], FPS * duration)
        self.assertAlmostEqual(row["audio_frames"] * 1024 / 48000, duration, delta=1)
        if "error" in row:
            self.assertNotIn("offsets_us", row)
            self.assertNotIn("max_abs_ms", row)
            return
        offsets = row["offsets_us"]
        self.assertEqual(len(offsets), duration - 1)
        self.assertTrue(all(type(value) is int for value in offsets))
        self.assertEqual(summarize_offsets(offsets)["max_abs_ms"], row["max_abs_ms"])

    def test_hevc_marker_offsets(self):
        cases = json.loads((ROOT / "docs/benchmarks/phase-10-h265.json").read_text())
        self.assertEqual(len(cases), 5)
        for case in cases:
            external = case["upstream"] == "mediamtx"
            replaced = external and not case["absolute_timestamps"] and not case["low_delay"]
            modes = ("sender", "arrival", "direct") if external else ("sender", "arrival")
            for mode in modes:
                with self.subTest(source=case["upstream"], viewer=case["viewer"], mode=mode):
                    row = case[mode]
                    self.check_playback(row, case["seconds"])
                    if replaced and mode != "arrival":
                        self.assertEqual(row["error"], "unexpected tone before the first complete flash")
                        deltas = row["unverified_deltas_us"]
                        self.assertEqual(len(deltas), case["seconds"] - 1)
                        self.assertTrue(all(abs(t) > MAX_OFFSET_MS * 1000 for t in deltas))
                    else:
                        self.assertNotIn("error", row)
                        self.assertNotIn("unverified_deltas_us", row)

    def test_clock_comparison(self):
        records = json.loads((ROOT / "docs/benchmarks/phase-10-clocks.json").read_text())
        fields = ("publisher", "absolute_timestamps", "viewer", "join_s", "seconds", "rtcp_ms")
        cases = {tuple(row[key] for key in fields) for row in records}
        self.assertEqual(len(cases), 10)
        self.assertEqual(len(records), len(cases))
        period_us = 1024 * 1_000_000 / 48000
        for case in records:
            aligned = case["absolute_timestamps"] or case["publisher"] == "low-delay"
            for name in ("previous", "sender", "arrival", "direct"):
                with self.subTest(case=tuple(case[key] for key in fields), name=name):
                    row = case[name]
                    steps = {int(k): v for k, v in row["audio_step_counts_us"].items()}
                    self.assertTrue(all(count > 0 for count in steps.values()))
                    self.assertEqual(sum(steps.values()), row["audio_frames"] - 1)
                    if name in ("sender", "arrival"):
                        self.assertGreater(min(steps), 0)
                        self.assertLessEqual(max(abs(t - period_us) for t in steps), 5000)
                        if case["viewer"] == "ffmpeg":
                            self.assertEqual(row["dts_warnings"], 0)
                    if name == "arrival" or (name == "sender" and aligned):
                        self.assertNotIn("error", row)
                    elif name == "sender":
                        self.assertEqual(row.get("error"), "unexpected tone before the first complete flash")
                    self.check_playback(row, case["seconds"])
