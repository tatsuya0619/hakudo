import csv
import json
import unittest

from host import ROOT
from load import CASES, report, run

BENCH = ROOT / "docs" / "benchmarks"


class RecordedRuns(unittest.TestCase):
    directory = BENCH / "phase-3"

    def read(self, name):
        return json.loads((self.directory / (name + ".json")).read_text())

    def test_same_input_and_first_gop_as_the_reference(self):
        baseline = json.loads((BENCH / "phase-2.json").read_text())
        data = self.read("load")
        self.assertEqual(data["input_sha256"], baseline["input"]["normalized_sha256"])
        self.assertEqual(data["mediamtx_sha256"], baseline["binary_sha256"])
        original, control = data["capture"], data["mediamtx_capture"]
        self.assertEqual(original["input_packets"], original["output_packets"])
        self.assertEqual(original["input_packets"], control["input_packets"])
        self.assertEqual(original["frames"], control["frames"])
        self.assertEqual(original["frames"], baseline["input"]["gop"])
        self.assertEqual(original["showinfo_sha256"], control["showinfo_sha256"])

    def test_join_loss_delivery_and_release(self):
        cases = self.read("load")["cases"]
        self.assertEqual(set(cases), set(CASES) | {"mediamtx-100-late", "mediamtx-100-reconnect"})
        for name, case in cases.items():
            key = name.removeprefix("mediamtx-")
            count, mode = run.CASES[key][:2]
            with self.subTest(case=name):
                total = 0
                for group in ("Regular", "Affected"):
                    if group not in case:
                        continue
                    row = case[group]
                    report.validate_windows(mode, row | {"group": group})
                    total += row["Readers"]
                    self.assertEqual(row["Expected"] + row["Excluded"], 4528 * row["Readers"])
                    self.assertEqual(row["Received"] + row["Missing"], row["Expected"])
                    self.assertEqual((row["Reordered"], row["Duplicate"]), (0, 0))
                    if group == "Regular":
                        self.assertEqual((row["Missing"], row["Cuts"], row["MaxMissing"]), (0, 0, 0))
                    elif mode in ("late", "reconnect"):
                        self.assertEqual((row["IDRMissing"], row["Cuts"]), (0, 0))
                        self.assertEqual(row["Missing"], row["WaitMissing"])
                        self.assertGreater(row["FirstUs"], 0)
                        self.assertGreaterEqual(row["IDRUs"], row["FirstUs"])
                    else:
                        self.assertEqual(sum(row["ServerClose"].values()), row["Readers"])
                self.assertEqual(total, count)
                if key == name:
                    server = case["Server"]
                    self.assertEqual(server["fd_before"], server["fd_after"])
                    self.assertLessEqual(server["peak_budget_bytes"], 64 << 20)
                    self.assertLessEqual(server["peak_stream_bytes"], 32 << 20)
                    for k in ("active_after", "refs_after", "queued_after", "log_drops"):
                        self.assertEqual(server[k], 0)

    def test_actual_decoders_and_restarts(self):
        playback = self.read("playback")
        with (BENCH / "phase-2-interop.csv").open() as stream:
            first = next(csv.DictReader(stream))
        self.assertEqual(playback["showinfo_sha256"], first["showinfo_sha256"])
        self.assertEqual(playback["frames_each"], int(first["frames"]))
        self.assertEqual(len(playback["first_decode_ms"]), 2)
        recovery = self.read("recovery")
        self.assertEqual(len(recovery["rounds"]), 3)
        for trial in recovery["rounds"]:
            for mode in ("planned", "slow", "stop"):
                row = trial[mode]
                self.assertEqual(row["attempts"], 1)
                self.assertIn(str(row["frames"]), recovery["showinfo_sha256"])
                self.assertGreaterEqual(
                    row["observed_to_decode_ms"], recovery["retry_ms"] + row["launch_to_decode_ms"] - 0.001
                )


class Phase4Regression(RecordedRuns):
    directory = BENCH / "phase-4" / "regression"

    def test_same_binary_as_main_comparison(self):
        main = json.loads((self.directory.parent / "main/metadata.json").read_text())
        self.assertEqual(self.read("load")["binary_sha256"], main["binary_sha256"]["myaku"])


class Phase5Regression(RecordedRuns):
    directory = BENCH / "phase-5" / "regression"
