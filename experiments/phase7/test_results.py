import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from measure import check_log
from results import LIMITS, ROOT, VIEWERS, order, report, summarize, verdict


def sample(paths):
    return dict(
        paths=paths, rep=1, mode="complete", InputPackets=4528, InputBytes=5091333,
        Received=4528000, Bytes=5091333000, BeforeDrainBytes=5091333000, AfterEnd=0, OverFrame=0,
        sources=paths, viewers=VIEWERS, fd_before=7, fd_after=7, fds=7 + paths + VIEWERS,
        peak_stream=8 << 20, peak_reserved=20 << 20, sample_ms=20000, ElapsedMs=20000,
        counts=193, rss=10 << 20, peak=11 << 20, cpu=18, host_pct=12, max_gap_ms=110,
        load_cpu=80, SendLagMaxUs=2200, P99us=12000, WorstPathP99us=12000, MaxUs=16000,
    )


class MeasurementTests(unittest.TestCase):
    def test_saved_series_has_five_pairs(self):
        root = ROOT / "docs/benchmarks/phase-7"
        for directory in (root, root / "initial"):
            with self.subTest(series=directory.name), redirect_stdout(StringIO()):
                self.assertEqual(json.loads((directory / "metadata.json").read_text())["rounds"], 5)
                summarize(directory)

    def test_recompute_complete_pairs_only(self):
        self.assertEqual(list(order(5))[:4], [(1, 1), (1, 100), (2, 100), (2, 1)])
        info = json.loads((ROOT / "docs/benchmarks/phase-2.json").read_text())["input"]
        meta = dict(rounds=1, input=info, limits=LIMITS, viewers=VIEWERS)
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            root = Path(tmp)
            (root / "metadata.json").write_text(json.dumps(meta))
            report.save_csv(root / "runs.csv", [sample(1), sample(100)])
            summarize(root)
            meta["rounds"] = 5
            (root / "metadata.json").write_text(json.dumps(meta))
            with self.assertRaises(ValueError):
                summarize(root)

    def test_work_and_measurement_failures_are_separate(self):
        row = sample(100)
        for bad in ({"Received": 4527999}, {"sources": 99}, {"fd_after": 8}, {"AfterEnd": 1}):
            self.assertEqual(verdict(row | bad), "delivery or accounting")
        for bad in ({"SendLagMaxUs": 33334}, {"max_gap_ms": 251}, {"load_cpu": 1400}, {"host_pct": 80}):
            self.assertEqual(verdict(row | bad), "invalid measurement")
        self.assertNotEqual(verdict({"mode": "load failed"}), "ok")

    def test_transport_pairs_use_the_same_limits_and_exactly_one_path(self):
        cases = ("rtsp", "rtsps")
        self.assertEqual(list(order(5, cases))[:4], [(1, "rtsp"), (1, "rtsps"), (2, "rtsps"), (2, "rtsp")])
        limits = LIMITS | {"process_limit": 256 << 20}
        info = json.loads((ROOT / "docs/benchmarks/phase-2.json").read_text())["input"]
        meta = dict(rounds=1, input=info, limits=limits, viewers=VIEWERS)
        plain = sample(1) | {"case": "rtsp"}
        secure = sample(1) | {"case": "rtsps", "peak_reserved": 140 << 20}
        self.assertEqual(verdict(secure), "delivery or accounting")
        self.assertEqual(verdict(secure, limits), "ok")
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            root = Path(tmp)
            (root / "metadata.json").write_text(json.dumps(meta))
            runs = root / "runs.csv"
            report.save_csv(runs, [plain, secure])
            summarize(root, transports=cases, limits=limits)
            for bad in [plain, sample(100) | {"case": "rtsps"}, secure | {"Received": 1}]:
                runs.unlink()
                report.save_csv(runs, [plain, bad])
                with self.assertRaises(ValueError):
                    summarize(root, transports=cases, limits=limits)

    def test_every_generation_needs_its_own_viewers(self):
        info = dict(frames=720, gop=60, rtp_packets=5485)
        source = dict(event="source_end", idr=12, frames=720, rtp=5485,
                      missing=0, duplicate=0, late=0, damaged=0, incomplete=0)
        close = dict(event="closed", status="200", pending=0, reason="eof")
        rows = []
        for gen in ("2", "3"):
            rows.append(dict(source, gen=gen))
            rows.append(dict(close, gen=gen, state="Stage.Recording", token=gen))
            rows.extend(dict(close, gen=gen, state="Stage.Playing", rtp=5485) for _ in range(500))
        rows.append(dict(event="stopped", refused=0, peak=50000, peak_stream=20000))
        self.assertEqual(check_log(rows, 2, info)["viewers"], VIEWERS)
        rows[2]["gen"] = "3"
        with self.assertRaises(ValueError):
            check_log(rows, 2, info)
