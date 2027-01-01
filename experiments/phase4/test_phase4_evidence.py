import csv
import json
import unittest

import ranges
import recovery_report
from cases import ROOT, ROUNDS, SEND_BUFFERS, SERVERS, Case
from results import assess, delivered, mixed, quality, read, rejoined

DATA = ROOT / "docs/benchmarks/phase-4"


class Evidence(unittest.TestCase):
    def test_comparisons_share_the_source_and_input(self):
        profiles = json.loads((DATA / "profiles.json").read_text())
        self.assertEqual(set(profiles), {"phase3", "batch", "input", *SERVERS})
        reference = json.loads((DATA / "main/metadata.json").read_text())
        for suite, before, after in (
            ("batch", "phase3", "batch"),
            ("input", "batch", "input"),
            ("initial", "mtx1", "cut"),
            ("main", "mtx1", "cut"),
            ("buffer", "mtx2", "resume"),
        ):
            meta = json.loads((DATA / suite / "metadata.json").read_text())
            self.assertEqual(meta["sdp_sha256"], reference["sdp_sha256"])
            self.assertEqual(meta["input"]["normalized_sha256"], reference["input"]["normalized_sha256"])
            if meta["suite"] != "tuning":
                self.assertEqual(meta["source_sha256"], reference["source_sha256"])
            for name, digest in reference["source_sha256"].items():
                if name.startswith("experiments/phase2/"):
                    self.assertEqual(meta["source_sha256"][name], digest)
            key = "original" if meta["suite"] == "tuning" else "mediamtx"
            self.assertEqual(meta["binary_sha256"][key], profiles[before]["binary_sha256"])
            self.assertEqual(meta["binary_sha256"]["myaku"], profiles[after]["binary_sha256"])
        for p in profiles.values():
            self.assertEqual(p["received"], 4528000)
            self.assertGreater(p["unix_syscalls"], 0)
            self.assertAlmostEqual(p["elapsed_ms"], 20000, delta=100)

    def test_all_regular_viewers_and_planned_joins(self):
        timing_failures = set()
        for name in ("batch", "input", "initial", "main", "buffer"):
            for case, trials in read(DATA / name).items():
                self.assertEqual(len(trials), ROUNDS)
                for row in trials:
                    with self.subTest(suite=name, case=case.key, rep=row["rep"]):
                        self.assertTrue(delivered(row))
                        group = row["Regular"]
                        self.assertEqual(group["WarmMissing"], group["Readers"] if case.parallelism else 0)
                        if not quality(row):
                            timing_failures.add((name, case.key, row["rep"]))
                        if case.mode == "reconnect":
                            self.assertTrue(rejoined(row, wait_for_idr=not case.parallelism))

        self.assertEqual(timing_failures, {("initial", "resume-100-normal", 4)})

    def test_published_decisions_against_both_references(self):
        initial, main, buffer = (read(DATA / name) for name in ("initial", "main", "buffer"))
        for ref in ("mtx1", "mtx2"):
            for server in ("cut", "resume"):
                goals = assess(main, server, ref)
                self.assertEqual(goals["paired"], ROUNDS)
                self.assertTrue(goals["target"] and goals["all_four"])
                self.assertEqual(assess(initial, server, ref)["delivery"], server == "cut")
                for mode in ("slow", "stop"):
                    result = mixed(main[Case(server, 1000, mode)], main[Case(ref, 1000, mode)])
                    self.assertEqual(result["passed"], server == "resume" and mode == "stop")
            for mode in ("slow", "stop"):
                comparison = mixed(buffer[Case("snd256", 1000, mode)], buffer[Case(ref, 1000, mode)])
                self.assertTrue(comparison["passed"])

    def test_public_tables_match_the_trials(self):
        self.assertEqual((DATA / "ranges.md").read_text(), ranges.render(DATA))

    def test_socket_options_and_finished_idrs(self):
        with (DATA / "sockets.csv").open(newline="") as stream:
            logs = list(csv.DictReader(stream))
        expected = {}
        for suite, mode in (("buffer", "slow"), ("buffer", "stop"), ("late", "stop")):
            for server, capacity in {"resume": 146988, **SEND_BUFFERS}.items():
                case = Case(server, 1000, mode)
                for rep in range(1, ROUNDS + 1):
                    expected[suite, case.key, rep] = (capacity, 100 if mode == "slow" else 50)
        for row in logs:
            capacity, count = expected.pop((row["suite"], row["case"], int(row["rep"])))
            self.assertEqual((int(row["min_snd"]), int(row["max_snd"])), (capacity, capacity))
            self.assertEqual((int(row["accepted"]), int(row["resumed_connections"])), (1001, 50))
            self.assertEqual(int(row["resumes"]), count)
        self.assertFalse(expected)

    def test_sequence_gap_diagnostic(self):
        data = json.loads((DATA / "gap.json").read_text())
        main = json.loads((DATA / "main/metadata.json").read_text())
        self.assertEqual(data["input_sha256"], main["input"]["normalized_sha256"])
        self.assertEqual(data["ffmpeg"], main["ffmpeg"])
        self.assertEqual(data["first_omitted"], 212)
        self.assertEqual(len(data["trials"]), 4)
        for t, (gap, rewrite, matched) in zip(
            data["trials"],
            [(2937, False, 120), (2937, True, 120), (3387, False, 0), (3387, True, 60)],
            strict=True,
        ):
            self.assertEqual((t["omitted_packets"], t["consecutive_seq"]), (gap, rewrite))
            self.assertEqual(t["expected"], 720 - t["restart_at"])
            self.assertEqual(t["matched"], matched)
            self.assertEqual(t["continuous"], matched == t["expected"])
            self.assertEqual(t["bad_cseq"], int(matched == 0))

    def test_interruption_is_separate_from_the_complete_comparison(self):
        data = json.loads((DATA / "interrupted.json").read_text())
        failure = data["interrupted"]
        self.assertEqual(failure["trial"], len(data["rows"]) + 1)
        self.assertEqual(failure["server"], "mtx2")
        self.assertEqual(failure["receiver_error"], "missing packet")
        self.assertIsNone(failure["regular_received"])
        self.assertEqual(failure["reported_drops"], sum(failure["reported_drops_by_second_jst"].values()))

    def test_decoded_pictures_and_reconnections(self):
        for folder, resume_after in (("recovery", 20), ("late", 20.5)):
            directory = DATA / folder
            meta = json.loads((directory / "metadata.json").read_text())
            self.assertEqual(meta["resume_after"], resume_after)
            flagged = {(2, "mtx2", "stop"): 107786, (4, "mtx2", "slow"): 1000} if folder == "recovery" else {}
            self.assertEqual(recovery_report.quality_issues(directory), list(flagged))
            for trial in meta["rows"]:
                if trial["mode"] != "planned":
                    self.assertEqual(trial["regular"], 4301600)
                    key = trial["rep"], trial["server"], trial["mode"]
                    if key in flagged:
                        self.assertEqual(trial["background"]["WarmMissing"], flagged[key])
            for (server, mode), rows in recovery_report.read(directory).items():
                with self.subTest(folder=folder, server=server, mode=mode):
                    self.assertTrue(all(r["retry_unmatched"] == 0 for r in rows))
                    if mode == "planned":
                        self.assertTrue(all(recovery_report.planned_ok(r) for r in rows))
                        continue
                    case = Case(server, 1000, mode)
                    self.assertEqual(len(rows), ROUNDS * case.affected)
                    if folder == "late" and case.resync:
                        self.assertTrue(all(r["first_end"] == "end" and not r["fresh"] for r in rows))
                        self.assertTrue(all(r["max_gap"] >= 3000 and r["bad_cseq"] == 1 for r in rows))
                    else:
                        self.assertTrue(all(r["fresh"] > 0 for r in rows))


class Phase5Comparison(unittest.TestCase):
    directory = DATA.parent / "phase-5"

    def test_fresh_checkout_reproduces_smoke_cases(self):
        sample = self.directory / "smoke"
        playback = json.loads((sample / "playback.json").read_text())
        expected = json.loads((self.directory / "regression/playback.json").read_text())
        self.assertEqual(playback["showinfo_sha256"], expected["showinfo_sha256"])
        self.assertEqual(playback["frames_each"], expected["frames_each"])
        self.assertEqual(len(playback["first_decode_ms"]), 2)
        cases = read(sample)
        self.assertEqual(set(cases), {Case(server, 100) for server in SERVERS})
        for case, (run,) in cases.items():
            with self.subTest(case=case.key):
                self.assertTrue(delivered(run) and quality(run))
                self.assertEqual(run["Regular"]["Received"], 452800)
                self.assertEqual(run["Regular"]["AfterEnd"], 0)
                self.assertEqual(run["Regular"]["WarmMissing"], 100 if case.parallelism else 0)

    def test_measurements_use_the_same_programs_and_inputs(self):
        base = json.loads((DATA / "main/metadata.json").read_text())
        current = json.loads((self.directory / "comparison/metadata.json").read_text())
        for key in ("input", "sdp_sha256", "source_sha256", "flags", "rounds"):
            self.assertEqual(base[key], current[key], key)
        for name in ("smoke", "initial"):
            meta = json.loads((self.directory / name / "metadata.json").read_text())
            for key in ("binary_sha256", "loader_sha256", "source_sha256", "sdp_sha256", "input"):
                self.assertEqual(meta[key], current[key], (name, key))

        profiles = json.loads((self.directory / "profiles.json").read_text())
        self.assertEqual(set(profiles), set(SERVERS))
        for name, profile in profiles.items():
            component = "mediamtx" if Case(name, 1000).parallelism else "myaku"
            self.assertEqual(profile["binary_sha256"], current["binary_sha256"][component])
            self.assertEqual(profile["server"], name)
            self.assertEqual(profile["received"], 4528000)
            self.assertGreater(profile["unix_syscalls"], 0)
            self.assertAlmostEqual(profile["elapsed_ms"], 20000, delta=100)

    def test_regular_delivery_and_drops_across_all_trials(self):
        for name, expected in (
            ("initial", {("mtx2-1000-normal", 4): 128039}),
            ("comparison", {("mtx2-1000-slow", 1): 104507, ("mtx2-1000-stop", 5): 108}),
        ):
            directory = self.directory / name
            runs = read(directory)
            warnings = {
                (w["case"], w["rep"]): w for w in json.loads((directory / "warnings.json").read_text())
            }
            self.assertEqual({key: w["reported_drops"] for key, w in warnings.items()}, expected)
            for case, trials in runs.items():
                for row in trials:
                    key = case.key, row["rep"]
                    with self.subTest(name=name, trial=key):
                        group = row["Regular"]
                        self.assertTrue(quality(row))
                        self.assertEqual(delivered(row), key not in expected)
                        self.assertEqual(group["Received"], group["Expected"])
                        self.assertEqual(group["AfterEnd"], 0)
                        base = group["Readers"] if case.parallelism else 0
                        self.assertEqual(group["WarmMissing"], base + expected.get(key, 0))
                        if case.mode == "reconnect":
                            self.assertTrue(rejoined(row, wait_for_idr=not case.parallelism))
                        if key in warnings:
                            w = warnings.pop(key)
                            counts = w["by_second_jst"].values()
                            self.assertEqual(sum(c["messages"] for c in counts), w["warnings"])
                            self.assertEqual(sum(c["reported_drops"] for c in counts), group["ReportedDrops"])
                            self.assertEqual(w["warm_missing"], group["WarmMissing"])
                            self.assertEqual(w["reported_drops"], group["ReportedDrops"])
                            self.assertEqual(
                                w["readers_with_warnings"], 3 if case.mode == "stop" else group["Readers"]
                            )
            self.assertFalse(warnings)

    def test_decisions_keep_the_two_suites_and_viewer_groups_separate(self):
        for name in ("initial", "comparison"):
            runs = read(self.directory / name)
            for server in ("cut", "resume"):
                for ref in ("mtx1", "mtx2"):
                    with self.subTest(suite=name, server=server, reference=ref):
                        goals = assess(runs, server, ref)
                        valid = (name, ref) != ("initial", "mtx2")
                        self.assertEqual(goals["paired"], ROUNDS)
                        for key in ("delivery", "target", "all_four"):
                            self.assertEqual(goals[key], valid)
                        for mode in ("slow", "stop"):
                            result = mixed(runs[Case(server, 1000, mode)], runs[Case(ref, 1000, mode)])
                            valid_mix = (name, ref) != ("comparison", "mtx2")
                            self.assertEqual(result["delivery"], valid_mix)
                            self.assertEqual(
                                result["passed"], valid_mix and server == "resume" and mode == "stop"
                            )
