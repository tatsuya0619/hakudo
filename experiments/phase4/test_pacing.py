import copy
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import pacing_report as report
from cases import HERE, ROOT, ROUNDS, Case
from pacing import DIRECT, PATTERNS, build, main_reference, order


class Pacing(unittest.TestCase):
    def test_publication_and_delivery_on_the_same_clock(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        build(work)
        shutil.copy(HERE / "pacing_test.go", work)
        files = sorted(p.name for p in work.glob("*.go"))
        subprocess.run(["go", "test", "-race", "-count=1", *files], cwd=work, check=True)

    def test_one_reference_and_three_servers_in_reversed_order(self):
        sequence = list(order())
        self.assertEqual(len(sequence), 9 * 7 * ROUNDS)
        pairs = [(label, case) for rep, label, case in sequence if rep == 1]
        self.assertEqual(len(set(pairs)), 63)
        for name in PATTERNS:
            self.assertIn((name, DIRECT), pairs)
            for server in ("cut", "mtx1", "mtx2"):
                for n in (1, 1000):
                    self.assertIn((name, Case(server, n)), pairs)
        for rep in range(1, ROUNDS + 1):
            self.assertEqual(
                [(name, case) for r, name, case in sequence if r == rep], pairs if rep % 2 else pairs[::-1]
            )

    def test_comparison_at_500_repeats_every_input_separately(self):
        sequence = list(order(suite="500"))
        self.assertEqual(len(sequence), len(PATTERNS) * 4 * ROUNDS)
        cases = {DIRECT, *(Case(server, 500) for server in ("cut", "mtx1", "mtx2"))}
        first = [(label, case) for rep, label, case in sequence if rep == 1]
        self.assertEqual(set(first), {(label, case) for label in PATTERNS for case in cases})
        for rep in range(2, ROUNDS + 1):
            self.assertEqual(
                [(label, case) for r, label, case in sequence if r == rep], first if rep % 2 else first[::-1]
            )

    def test_pilot_covers_all_25_ms_cases_and_extremes(self):
        pilot = list(order(pilot=True))
        self.assertEqual(len(pilot), 15)
        self.assertEqual(
            [row for row in pilot if row[1] == "even25"],
            [row for row in order() if row[:2] == (1, "even25")],
        )
        for rep, label, case in pilot:
            self.assertEqual(rep, 1)
            if label != "even25":
                self.assertIn(label, ("even5", "even30"))
                self.assertTrue(case == DIRECT or case.n == 1000)

    def test_comparison_requires_identical_servers_and_shared_sources(self):
        reference = main_reference(ROOT / "docs/benchmarks/phase-4/pacing")
        ref = copy.deepcopy(reference)
        ref.update(patterns={k: list(v) for k, v in PATTERNS.items()}, pilot=False)
        with self.assertRaises(ValueError):
            report.check_meta(ref, reference)
        for name in ("pacing.go", "pacing.py"):
            ref["source_sha256"]["experiments/phase4/" + name] = "a" * 64
        report.check_meta(ref, reference)
        for key in ("binary_sha256", "source_sha256", "input", "patterns"):
            changed = copy.deepcopy(ref)
            member = "normalized_sha256" if key == "input" else next(iter(ref[key]))
            changed[key][member] = "changed"
            with self.assertRaises(ValueError):
                report.check_meta(changed, reference)
        with self.assertRaises(ValueError):
            report.check_meta(ref | {"pilot": True}, reference)

    def test_adjacent_packets_exclude_warmup_and_first_of_each_frame(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "input.rtp"
        packet = bytes.fromhex("240000028060")
        end = bytes.fromhex("2400000280e0")
        path.write_bytes((packet + end) * 120 + packet * 2 + end + packet + end)
        self.assertEqual(list(report.adjacent_packets(path)), [241, 242, 244])

    def test_direct_gaps_exclude_frame_boundaries_and_missing_packets(self):
        arrival = [2, 102, 302, 50000, 50600, 0, 60000]
        trace = {"first": arrival, "last": arrival}
        result = report.direct_gaps(trace, [1, 2, 4, 5, 6])
        self.assertEqual(result["Gaps"], 3)
        self.assertEqual(result["ReceivedGapP50us"], 0.2)
        self.assertEqual(result["ReceivedGapP99us"], 0.6)
        with self.assertRaises(ValueError):
            report.direct_gaps(trace | {"last": [1, 2]}, [1])

    def test_lag_at_frame_edges_and_last_write(self):
        trace = {"deadline": 24_000_000_000, "writes": []}
        for i in range(720):
            head = i * 1_000_000_000 // 30
            tail = head + 20_000_000
            trace["writes"].extend(
                [
                    {"Target": head, "Start": head + 400_000},
                    {"Target": tail, "Start": tail + i * 1000},
                ]
            )
        self.assertEqual(
            report.write_lags(trace, "tail20"), {"HeadLagP50us": 400, "TailLagP50us": 419, "LastLagUs": 719}
        )
        trace["writes"].pop()
        with self.assertRaises(ValueError):
            report.write_lags(trace, "tail20")

    def test_schedule_and_drain_are_separate_checks(self):
        row = {
            "mode": "even5",
            "SpanErrorP50us": 1,
            "SpanErrorP95us": 10,
            "GapErrorP95us": 20,
            "SpanErrorP99us": 200,
            "GapErrorP99us": 100,
            "SendLagMaxUs": 1000,
            "host_pct": 18,
            "max_gap_ms": 110,
            "load_cpu": 120,
        }
        self.assertTrue(report.timed(row))
        for k in (
            "SpanErrorP50us",
            "SpanErrorP95us",
            "GapErrorP95us",
            "SpanErrorP99us",
            "GapErrorP99us",
            "SendLagMaxUs",
        ):
            self.assertFalse(report.timed(row | {k: 40000}))
        window = {"Regular": {"Readers": 1, "Bytes": 10000}, "InputBytes": 10000, "AfterDeadlineBytes": 10}
        self.assertTrue(report.within_window(window))
        self.assertFalse(report.within_window(window | {"AfterDeadlineBytes": 11}))
        self.assertFalse(report.within_window(window | {"Regular": {"Readers": 1, "Bytes": 9999}}))
