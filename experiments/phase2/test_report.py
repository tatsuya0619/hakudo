import hashlib
import tempfile
import unittest
from pathlib import Path

import report


class Delivery(unittest.TestCase):
    def test_totals(self):
        run = {"InputPackets": 10, "InputBytes": 900, "mode": "slow"}
        good = {
            "group": "Regular",
            "Readers": 3,
            "Expected": 30,
            "Received": 30,
            "Excluded": 0,
            "Missing": 0,
            "ReadersMissing": 0,
            "MaxMissing": 0,
            "OverFrame": 2,
            "Bytes": 2700,
            "BeforeResumeBytes": 2100,
            "LastFourBytes": 600,
            "Duplicate": 0,
            "Reordered": 0,
            "AfterEnd": 0,
            "P50us": 10,
            "P95us": 20,
            "P99us": 30,
            "MaxUs": 40,
        }
        report.validate(run, good)
        partial = good | {
            "Received": 27,
            "Missing": 3,
            "ReadersMissing": 2,
            "MaxMissing": 2,
            "Bytes": 2430,
            "LastFourBytes": 330,
        }
        report.validate(run, partial)
        for bad in [{"ReadersMissing": 1}, {"MaxMissing": 4}, {"OverFrame": 28}]:
            with self.subTest(changed=bad), self.assertRaises(ValueError):
                report.validate(run, partial | bad)
        report.validate(run, good | {"AfterEnd": 1, "LastFourBytes": 510})
        report.validate(
            run | {"mode": "late"},
            good
            | {
                "group": "Affected",
                "Expected": 29,
                "Excluded": 1,
                "Received": 29,
                "LastFourBytes": 510,
                "Bytes": 2610,
            },
        )
        for changed in [
            {"Expected": 29},
            {"Received": 29},
            {"Missing": 1},
            {"Bytes": 2699},
            {"LastFourBytes": 700},
            {"AfterEnd": 1},
            {"Duplicate": 1},
            {"Reordered": 1},
            {"P95us": 5},
            {"P99us": 50},
            {"Expected": 29, "Excluded": 1, "Received": 28, "Missing": 1},
            {"group": "Affected", "Expected": 29, "Excluded": 1, "Received": 28, "Missing": 1},
            {"group": "Affected", "Bytes": 2699, "LastFourBytes": 599},
        ]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                report.validate(run, good | changed)

    def test_join_windows(self):
        group = {
            "group": "Affected",
            "Readers": 1,
            "Expected": 100,
            "Received": 88,
            "Missing": 12,
            "WaitExpected": 10,
            "WaitMissing": 10,
            "IDRExpected": 80,
            "IDRReceived": 79,
            "IDRMissing": 1,
            "OverFrame": 3,
            "MinOnTime": 0.85,
        }
        report.validate_windows("reconnect", group)
        for changed in [
            {"IDRReceived": 78},
            {"WaitMissing": 11},
            {"MinOnTime": 1.2},
            {"MinOnTime": 0.8},
            {"Missing": 10},
            {"IDRExpected": 100},
            {"group": "Regular"},
        ]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                report.validate_windows("reconnect", group | changed)
        with self.assertRaises(ValueError):
            report.validate_windows("late", group)
        with self.assertRaises(ValueError):
            report.validate_windows("late", {"WaitExpected": 0})

    def test_window_and_payload(self):
        block = b"$\0\0\r\x80\xe0" + bytes(10) + b"\x01"
        bigger = b"$\0\0\x0e\x80\xe0" + bytes(10) + b"\x01\x02"
        wire = block * 8 + bigger
        normalized = (block[:6] + block[16:]) * 8 + bigger[:6] + bigger[16:]
        info = {"frames": 9, "fps": 30, "normalized_sha256": hashlib.sha256(normalized).hexdigest()}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.rtp"
            path.write_bytes(wire)
            self.assertEqual(report.peak_window(path, info), {"max_packets": 8, "max_wire_bytes": 137})
            for bad in [wire[:-1], wire[:-1] + b"\x03", wire[: -len(bigger)]]:
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    report.peak_window(path, info)

    def test_interop(self):
        header = "rep,pkt_size,start_frame,repacketized,first_ms,frames,showinfo_sha256\n"
        rows = []
        for rep in range(1, 6):
            for label in ("1200", "default") if rep % 2 else ("default", "1200"):
                remux = int(label == "default")
                rows.append(f"{rep},{label},21,{remux},1710.5,180,{'a' * 64}\n")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.csv"
            path.write_text(header + "".join(rows))
            self.assertEqual(report.interop(path), {"1200": [1710.5] * 5, "default": [1710.5] * 5})
            for bad in [
                rows[:-1],
                rows + [rows[-1]],
                [rows[1], rows[0], *rows[2:]],
                [*rows[:-1], rows[-1].replace("180,", "179,")],
                [*rows[:-1], rows[-1].replace("aa", "bb")],
                [rows[0].replace("21,0", "21,1"), *rows[1:]],
                [rows[0].replace("1710.5", "nan"), *rows[1:]],
            ]:
                path.write_text(header + "".join(bad))
                with self.assertRaises(ValueError):
                    report.interop(path)

    def test_rss_uses_one_reader_with_identical_settings(self):
        def rows(n, sizes, procs=2, load=14):
            return [
                {
                    "n": n,
                    "mode": "normal",
                    "server_procs": procs,
                    "load_procs": load,
                    "queue": 64,
                    "timeout_s": 10,
                    "rss": s * 1024,
                }
                for s in sizes
            ]

        results = {
            "one": rows(1, [39, 40, 82]),
            "three": rows(3, [52, 61, 60]),
            "different-server": rows(3, [81], procs=1),
            "different-client": rows(3, [94], load=4),
        }
        self.assertEqual(report.rss_increments(results), {"three": 10})
        results["different-one"] = rows(1, [41], procs=1)
        self.assertEqual(report.rss_increments(results), {"three": 10, "different-server": 20})
