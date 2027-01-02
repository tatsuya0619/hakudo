"""Recompute the pull playback checks from decoded flash and tone offsets."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "experiments/phase9"))
from sync_markers import FPS, summarize_offsets


class PlaybackEvidence(unittest.TestCase):
    def test_recorded_playback(self):
        records = json.loads((ROOT / "docs/benchmarks/phase-10-pull.json").read_text())
        self.assertEqual(set(records), {
            "hakudo_rtsp", "hakudo_rtsps", "hakudo_rtsps_long", "mediamtx_direct", "mediamtx_relay",
        })
        for name, row in records.items():
            with self.subTest(name=name):
                duration = row["seconds"]
                self.assertEqual(row["video_frames"], FPS * duration)
                self.assertAlmostEqual(row["audio_frames"] * 1024 / 48000, duration, delta=1)
                offsets = row["offsets_us"]
                self.assertEqual(len(offsets), duration - 1)
                self.assertTrue(all(type(value) is int for value in offsets))
                self.assertEqual(summarize_offsets(offsets)["max_abs_ms"], row["max_abs_ms"])
