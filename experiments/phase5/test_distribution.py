import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from distribution import loaded_libraries
from try_mac import ROOT, compare, main, passed


class MacReproductionTests(unittest.TestCase):
    def test_old_python_stops_before_tool_checks_or_work_directory(self):
        with (
            patch("sys.argv", ["try_mac.py"]),
            patch("sys.version_info", (3, 9, 6)),
            patch("platform.python_version", return_value="3.9.6"),
            patch("shutil.which", side_effect=AssertionError),
            patch("tempfile.mkdtemp", side_effect=AssertionError),
            patch("sys.stderr", new_callable=io.StringIO) as error,
            self.assertRaises(SystemExit) as exit_status,
        ):
            main()
        self.assertEqual(exit_status.exception.code, 2)
        self.assertIn("3.10", error.getvalue())
        self.assertIn("3.9.6", error.getvalue())

    def test_late_sender_keeps_successful_delivery_out_of_valid_comparisons(self):
        root = ROOT / "docs/benchmarks/phase-5/try-mac"
        initial = compare(root / "initial")
        self.assertFalse(passed(initial))
        flagged = initial["cut-100-normal"]
        self.assertTrue(flagged["delivery"])
        self.assertFalse(flagged["quality"])
        self.assertGreater(flagged["send_lag_max_us"], 1e6 / 30)

    def test_recorded_smoke_checks_match_trials_and_binary(self):
        root = ROOT / "docs/benchmarks"
        old = root / "phase-5/try-mac"
        for directory, relay, expected in (
            (old / "initial", "myaku", False),
            (old / "repeat", "myaku", True),
            (root / "hakudo-smoke", "hakudo", True),
        ):
            with self.subTest(name=directory.name):
                summary = json.loads((directory / "summary.json").read_text())
                metadata = json.loads((directory / "metadata.json").read_text())
                self.assertEqual(summary["binary"]["sha256"], metadata["binary_sha256"][relay])
                self.assertTrue(summary["uninstalled"])
                self.assertEqual(summary["playback"]["frames_each"], 180)
                checks = compare(directory)
                self.assertEqual(passed(checks), expected)
                self.assertEqual(summary["comparison"].keys(), checks.keys())
                for case, recorded in summary["comparison"].items():
                    self.assertTrue({"received", "delivery", "quality"} <= recorded.keys())
                    self.assertEqual(recorded, {k: checks[case][k] for k in recorded})

    def test_smoke_requires_all_four_deliveries_and_valid_measurements(self):
        checks = compare(ROOT / "docs/benchmarks/phase-5/smoke")
        self.assertTrue(passed(checks))
        for row in checks.values():
            self.assertEqual(row["received"], 452800)
            for key in ("delivery", "quality"):
                row[key] = False
                self.assertFalse(passed(checks))
                row[key] = True
        checks.popitem()
        self.assertFalse(passed(checks))


class DyldTests(unittest.TestCase):
    binary = Path("/private/temp dir/hakudo")
    linked = "usr/lib/libSystem.B.dylib"
    prefix = "dyld[123]: <01234567-89AB-CDEF-0123-456789ABCDEF> "
    main = f"{prefix}{binary}\n"
    direct = f"{prefix}/{linked}\n"

    def test_report_only_unique_system_libraries(self):
        indirect = "usr/lib/system/libdyld.dylib"
        trace = self.main + self.prefix + "/" + indirect + "\n" + self.direct * 2
        self.assertEqual(loaded_libraries(trace, self.binary, 123, [self.linked]), [self.linked, indirect])

    def test_reject_missing_or_unexpected_images(self):
        valid = self.main + self.direct
        for trace in (
            "",
            self.main,
            self.direct,
            valid + "unknown format\n",
            valid + self.direct.replace("[123]", "[456]"),
            valid + self.prefix + "/opt/libextra.dylib\n",
            valid + self.prefix + "/usr/lib/../../opt/libextra.dylib\n",
        ):
            with self.subTest(trace=trace), self.assertRaises(ValueError):
                loaded_libraries(trace, self.binary, 123, [self.linked])
