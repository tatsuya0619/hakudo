import unittest

from fixture import probe
from interop import command, playback_command


class Showinfo(unittest.TestCase):
    def test_split_line_and_unrelated_checksum(self):
        log = (
            b"n: 0 pts: 5 type:I checksum:AB123456 plane_checksum:[FF112233]\n"
            b"n: 1 pts: 6 type:P Failed reading RTSP data: End of file\n"
            b"[Parsed_showinfo_0] checksum:0BDE3992 plane_checksum:[D0C01234]\n"
        )
        self.assertEqual(probe["showinfo_checksums"](log), [b"AB123456", b"0BDE3992"])

    def test_no_missing_or_duplicate_records(self):
        frame = b"n: 0 pts: 0 checksum:DEADBEEF\n"
        for bad in [
            frame + frame,
            frame.replace(b"n: 0", b"n: 1"),
            frame + b"n: 1 pts: 1\n",
            frame + b"checksum:DEADBEEF\n",
            frame.replace(b"checksum:", b"plane_checksum:"),
            b"checksum:DEADBEEF\n",
        ]:
            with self.subTest(log=bad), self.assertRaises(ValueError):
                probe["showinfo_checksums"](bad)

    def test_same_encoding_for_reference_and_live(self):
        ref = command(True, False)
        live = command(True, True)
        self.assertNotIn("-re", ref)
        self.assertIn("-re", live)
        self.assertEqual(ref[ref.index("-f") :], live[live.index("-f") :])
        self.assertEqual(live[:-2], command(False, True))
        self.assertEqual(live[-2:], ["-pkt_size", "1200"])

    def test_playback_defaults_change_only_b_frames_and_packet_size(self):
        for realtime in (False, True):
            legacy = playback_command(realtime=realtime, ffmpeg_defaults=False)
            self.assertEqual(legacy, command(True, realtime))
            for flag, value in (("-bf", "0"), ("-pkt_size", "1200")):
                pos = legacy.index(flag)
                self.assertEqual(legacy.pop(pos + 1), value)
                legacy.pop(pos)
            self.assertEqual(playback_command(realtime=realtime, ffmpeg_defaults=True), legacy)
