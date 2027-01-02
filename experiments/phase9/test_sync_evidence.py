"""Recompute the recorded flash and tone results without FFmpeg or the relay."""

import json
import unittest
from pathlib import Path

from sync_markers import summarize_offsets

SAVED = Path(__file__).resolve().parents[2] / "docs" / "benchmarks" / "phase-9"


class SyncEvidence(unittest.TestCase):
    def check_record(self, name, lengths):
        result = json.loads((SAVED / f"{name}.json").read_text())
        prefix = name.removesuffix("-clock")
        minutes = json.loads((SAVED / f"{prefix}-offsets-us.json").read_text())
        self.assertEqual([len(m) for m in minutes], lengths)
        offsets = [us for minute in minutes for us in minute]
        self.assertTrue(all(type(us) is int for us in offsets))
        self.assertEqual(result["audio_minus_video"], summarize_offsets(offsets))
        duration = result["duration_s"] - 2
        self.assertEqual(result["video_frames"], 30 * duration)
        self.assertAlmostEqual(result["audio_frames"] * 1024 / result["rate_hz"], duration, delta=1)
        self.assertGreaterEqual(result["viewer_rtcp"], 2 * (duration * 1000 // result["rtcp_ms"]))
        return result

    def test_both_master_clocks(self):
        for clock in ("audio", "video"):
            with self.subTest(clock=clock):
                result = self.check_record(f"{clock}-clock", [57] + [60] * 29)
                self.assertEqual(result["master_clock"], clock)
                self.assertEqual(result["duration_s"], 1800)
                self.assertEqual(result["rtcp_ms"], 10000)
                self.assertFalse(result["tls"])
                self.assertEqual((result["rate_hz"], result["channels"]), (48000, 2))

    def test_both_transports(self):
        for scheme, rate, channels, size in (("rtsp", 48000, 2, None), ("rtsps", 44100, 1, 300)):
            with self.subTest(scheme=scheme):
                result = self.check_record(f"smoke-{scheme}", [13])
                self.assertEqual(result["duration_s"], 16)
                self.assertEqual(result["rtcp_ms"], 1000)
                self.assertEqual(result["tls"], scheme == "rtsps")
                self.assertEqual(result["audio_first"], scheme == "rtsps")
                self.assertEqual((result["rate_hz"], result["channels"]), (rate, channels))
                self.assertEqual(result["packet_size"], size)
