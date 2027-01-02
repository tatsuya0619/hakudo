"""Synthetic controls for the decoded A/V evidence, independent of FFmpeg."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import recovery
from playback import encoder, playback_progress
from sync_markers import analyze, summarize


class PlaybackTests(unittest.TestCase):
    def fixture(self, *, delay=0.02, skip=None):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (directory / "ffplay.log").write_text("Video: h264\nAudio: aac (LC), 48000 Hz, stereo\n")
        with (directory / "video.log").open("w") as out:
            for i in range(180):
                pts = 2 + i / 30 if i else "NOPTS"
                out.write(f"frame:{i} pts:{i * 3000} pts_time:{pts}\n")
                out.write(f"lavfi.signalstats.YAVG={235 if i % 30 == 0 else 16}\n")
        with (directory / "audio.log").open("w") as out:
            for i in range(282):
                if i == skip:
                    continue
                pts = 2 + i * 1024 / 48000
                out.write(f"frame:{i} pts:{i * 1024} pts_time:{pts}\n")
                for second in range(3, 8):
                    onset = second + delay
                    if pts <= onset < pts + 1024 / 48000:
                        out.write(f"lavfi.silence_end={onset}\n")
                out.write("lavfi.astats.Overall.Number_of_samples=1024.000000\n")
        return directory

    def test_timeout_diagnostic_separates_publication_and_player_progress(self):
        directory = self.fixture()
        (directory / "server.log").write_text("event=accepted\n")
        self.assertEqual(playback_progress(directory), "published=no source_end, last player clock=unavailable")
        (directory / "server.log").write_text("event=source_end frames=240 audio_aus=375\n")
        line = "6.02 A-V: -0.023 fd=   0 aq=    2KB vq=   11KB"
        (directory / "ffplay.log").write_text(f"1.25 A-V:  0.001 fd= 0 aq= 1KB vq= 1KB\r{line} sq= 0B\r")
        self.assertEqual(playback_progress(directory), f"published=240 pictures, 375 AAC units, last player clock={line}")

    def test_recovery_replay_does_not_accumulate_timer_delays(self):
        elapsed = 0

        def slow_timer(delay):
            nonlocal elapsed
            self.assertGreater(delay, 0)
            elapsed += delay + 0.05

        sent = []
        source = SimpleNamespace(socket=SimpleNamespace(sendall=sent.append))
        packets = [b"$\x00\x00\x02\x80\x00", b"$\x02\x00\x02\x80\xe1", b"$\x00\x00\x02\x80\xe0"] * 60
        clock = SimpleNamespace(monotonic=lambda: elapsed, sleep=slow_timer)
        with patch.object(recovery, "time", clock):
            recovery.send(source, packets)
        self.assertEqual(sent, packets)
        self.assertGreaterEqual(elapsed, 0.6)
        self.assertLessEqual(elapsed, 0.651)

    def test_join_and_shared_clock(self):
        result = analyze(self.fixture(), 8, 48000, False)
        self.assertEqual((result["video_frames"], result["audio_frames"]), (180, 282))
        self.assertEqual(result["audio_minus_video"]["pairs"], 5)
        self.assertEqual(result["audio_minus_video"]["median_ms"], 20)

    def test_hevc_low_delay_does_not_request_b_frames_without_lookahead(self):
        regular = encoder(12, 48000, codec="h265")
        low = encoder(12, 48000, codec="h265", low_delay=True)
        self.assertIn("bframes=3", regular[regular.index("-x265-params") + 1])
        self.assertNotIn("zerolatency", regular)
        self.assertIn("bframes=0", low[low.index("-x265-params") + 1])
        self.assertIn("zerolatency", low)

    def test_viewer_must_decode_the_selected_video_codec(self):
        directory = self.fixture()
        with self.assertRaisesRegex(ValueError, "unexpected ffplay streams"):
            analyze(directory, 8, 48000, False, codec="h265")
        (directory / "ffplay.log").write_text("Video: hevc (Main)\nAudio: aac (LC), 48000 Hz, stereo\n")
        result = analyze(directory, 8, 48000, False, codec="h265")
        self.assertEqual(result["audio_minus_video"]["pairs"], 5)
        with self.assertRaisesRegex(ValueError, "unexpected ffplay streams"):
            analyze(directory, 8, 48000, False)

    def test_ffmpeg_zero_timestamp_only_applies_to_the_joining_idr(self):
        directory = self.fixture()
        (directory / "ffplay.log").rename(directory / "ffmpeg.log")
        video = directory / "video.log"
        video.write_text(video.read_text().replace("pts_time:NOPTS", "pts_time:0"))
        result = analyze(directory, 8, 48000, False, viewer="ffmpeg")
        self.assertEqual(result["video_frames"], 180)
        self.assertEqual(result["audio_minus_video"]["median_ms"], 20)
        self.assertEqual(result["clock_samples"], 0)
        lines = video.read_text().splitlines()
        lines[4] = "frame:2 pts:0 pts_time:0"
        video.write_text("\n".join(lines) + "\n")
        with self.assertRaisesRegex(ValueError, "timestamp gap at video.log frame 2"):
            analyze(directory, 8, 48000, False, viewer="ffmpeg")

    def test_delayed_content_with_perfect_frame_timestamps_fails(self):
        with self.assertRaisesRegex(ValueError, "offset"):
            analyze(self.fixture(delay=0.2), 8, 48000, False)

    def test_missing_audio_between_markers_fails(self):
        with self.assertRaisesRegex(ValueError, "frame number"):
            analyze(self.fixture(skip=24), 8, 48000, False)

    def test_missing_audio_with_contiguous_decoder_indexes_fails(self):
        directory = self.fixture()
        audio = directory / "audio.log"
        lines = audio.read_text().splitlines()
        lines[2] = "frame:1 pts:2048 pts_time:2.042667"
        audio.write_text("\n".join(lines) + "\n")
        with self.assertRaisesRegex(ValueError, "timestamp gap"):
            analyze(directory, 8, 48000, False)

    def test_eighty_millisecond_limit_is_inclusive(self):
        result = analyze(self.fixture(delay=0.08), 8, 48000, False)
        self.assertEqual(result["audio_minus_video"]["max_abs_ms"], 80)

    def test_missing_or_shifted_marker_fails(self):
        flashes = [3, 4, 5, 6, 7]
        for beeps in ([3, 4, 6, 7], [2, 3, 4, 5, 6], [2, 3, 4, 6, 7], [2.8, *flashes]):
            with self.subTest(beeps=beeps), self.assertRaises(ValueError):
                summarize(flashes, beeps)

    def test_even_windows_keep_half_microsecond_medians(self):
        flashes = list(range(3, 11))
        offsets = [20, 20, 21, 21, 17, 17, 17, 17]
        result = summarize(flashes, [t + us / 1_000_000 for t, us in zip(flashes, offsets, strict=True)])
        self.assertEqual(result["first_window_median_ms"], 0.0205)
        self.assertEqual(result["last_window_median_ms"], 0.017)
        self.assertEqual(result["drift_ms"], -0.0035)

    def test_drift_and_minute_bins(self):
        flashes = list(range(3, 1800))
        result = summarize(flashes, [t * 1.00001 for t in range(2, 1800)])
        self.assertEqual(result["pairs"], 1797)
        self.assertEqual([m["pairs"] for m in result["minutes"]], [57] + [60] * 29)
        self.assertEqual(result["drift_ms"], 17.37)
        with self.assertRaisesRegex(ValueError, "drift"):
            summarize(flashes, [t * 1.00003 for t in flashes])
