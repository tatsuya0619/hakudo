import unittest

from criteria import PERIOD, SECOND, Verdict, check_joins, check_windows, packets


class CriteriaTests(unittest.TestCase):
    def window(self, **fields):
        w = {
            "start_s": 0,
            "end_s": 1,
            "input": 100,
            "received": 100,
            "over_frame": 1,
            "p99_us": 33334,
            "duplicate": 0,
            "reordered": 0,
            "late_frames": 0,
            "max_lag_ns": PERIOD - 1,
            "host_pct": 40,
            "load_pct": 99,
            "samples": 10,
            "span_ns": SECOND,
            "max_poll_ns": 250_000_000,
        }
        trial = {
            "seconds": 1,
            "warmup": 0,
            "send_ns": SECOND,
            "sampling_ns": SECOND,
            "start_sample_ns": 0,
            "missing_load_samples": 0,
        }
        v = Verdict()
        check_windows(v, [w | fields], trial, [(0, 1)], [100] * 24, 1)
        return v

    def test_exact_deadline_uses_unrounded_tail_count(self):
        self.assertEqual(self.window().state(), "pass")
        self.assertEqual(self.window(over_frame=2).state(), "fail")
        self.assertEqual(self.window(received=99, duplicate=1).state(), "fail")
        self.assertEqual(self.window(reordered=1).state(), "fail")
        self.assertEqual(self.window(p99_us=33335).state(), "inconclusive")

    def test_inconclusive_windows_are_never_passes(self):
        for key, value in (
            ("samples", 7),
            ("max_poll_ns", 250_000_001),
            ("max_lag_ns", PERIOD),
            ("host_pct", 80),
            ("load_pct", 1400),
            ("input", 99),
        ):
            with self.subTest(field=key):
                self.assertEqual(self.window(**{key: value}).state(), "inconclusive")

    def test_packet_count_continues_at_the_half_loop(self):
        counts = [i + 1 for i in range(24)]
        self.assertNotEqual(packets(counts, 300) * 2, packets(counts, 600))
        self.assertEqual(packets(counts, 7500) - packets(counts, 300), 300 * sum(counts))

    def test_live_decode_requires_the_selected_viewer_and_first_idr(self):
        row = {
            "round": 1,
            "viewers": 50,
            "required": 800,
            "missing": 0,
            "empty_ticks": 0,
            "host_peak_pct": 20,
            "delay_min_ns": 0,
            "first_start_ns": 5 * SECOND,
            "last_result_ns": 8 * SECOND,
            "cpu_from_ns": 5 * SECOND,
            "cpu_until_ns": 9 * SECOND,
            "first_idr_min": 180,
            "first_idr_max": 180,
        }
        pic = {
            "round": 1,
            "reader": 0,
            "decoded_idr": 180,
            "required_idr": 180,
            "sha256": "a",
            "elapsed_ns": 3 * SECOND,
        }

        def verify(rows, pictures):
            v = Verdict()
            check_joins(v, "churn", rows, pictures, {"idr": {"180": "a", "240": "b"}}, 1, 50)
            return v.state()

        self.assertEqual(verify([row], [pic]), "pass")
        self.assertEqual(verify([], []), "inconclusive")
        self.assertEqual(verify([row | {"missing": 1}], [pic]), "fail")
        self.assertEqual(verify([row | {"host_peak_pct": 80}], [pic]), "inconclusive")
        self.assertEqual(verify([row | {"cpu_until_ns": 7 * SECOND}], [pic]), "inconclusive")
        for pictures in (
            [],
            [pic, pic],
            [pic | {"reader": 1}],
            [pic | {"sha256": "b"}],
            [pic | {"decoded_idr": 240, "sha256": "b"}],
            [pic | {"elapsed_ns": 3 * SECOND + 1}],
        ):
            with self.subTest(pictures=pictures):
                self.assertEqual(verify([row], pictures), "fail")
