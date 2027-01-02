"""Keep the saved protected-delivery measurements reproducible."""

import json
import unittest
from contextlib import redirect_stdout
from io import StringIO

from compare import HERE, LIMITS_8, TRANSPORTS, order, summarize
from results import report, verdict

SAVED = HERE.parents[1] / "docs/benchmarks/phase-8"


class DeliveryEvidence(unittest.TestCase):
    def test_ten_paired_transport_runs(self):
        self.assertEqual(json.loads((SAVED / "metadata.json").read_text())["rounds"], 5)
        with redirect_stdout(StringIO()):
            summarize(SAVED, transports=TRANSPORTS, limits=LIMITS_8)

    def test_all_tuning_trials_are_present_and_valid(self):
        trials = report.read_rows(SAVED / "tuning.csv")
        series = (("socket", ("standard", "nodelay", "both", "release")), ("frame", ("batch", "release")))
        for name, cases in series:
            for rep, variant in order(5, cases):
                row = next(trials)
                self.assertEqual((row["group"], row["rep"], row["case"], row["paths"]), (name, rep, variant, 1))
                self.assertEqual(verdict(row, LIMITS_8), "ok")
        self.assertIsNone(next(trials, None))
