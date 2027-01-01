import sys
from pathlib import Path
from statistics import median

from cases import MODES
from recovery_report import by_trial, quality_issues
from recovery_report import read as read_recovery
from results import cuts, read, received, values


def span(xs, divisor=1):
    if not xs:
        return "—"
    return f"{median(xs) / divisor:.2f} [{min(xs) / divisor:.2f}–{max(xs) / divisor:.2f}]"


def table(head, rows):
    yield "| " + " | ".join(head) + " |"
    yield "| --- |" + " ---: |" * (len(head) - 1)
    for row in rows:
        yield "| " + " | ".join(str(item) for item in row) + " |"
    yield ""


def mbps(row):
    regular = row["Regular"]
    return (regular["BeforeResumeBytes"] + regular["LastFourBytes"]) * 8 / row["ElapsedMs"] / 1000


def resources(runs):
    for case, rows in runs.items():
        yield (
            f"`{case.key}`",
            span(values(rows, "cpu")),
            span(values(rows, "peak"), 2**20),
            span(values(rows, "rss"), 2**20),
            span([mbps(row) for row in rows]),
        )


def latency(runs):
    for case, rows in runs.items():
        yield (
            f"`{case.key}`",
            *(span(values(rows, k), 1000) for k in ("P50us", "P95us", "P99us")),
            span([100 * x for x in values(rows, "MinOnTime")]),
            max(values(rows, "MaxMissing")),
        )


def affected(runs):
    for case, rows in runs.items():
        if case.mode not in MODES:
            continue
        group = [r["Affected"] for r in rows]
        yield (
            f"`{case.key}`",
            f"{received(rows):.2%}",
            span([100 * r["Received"] / r["Expected"] for r in group]),
            sum(r["Missing"] for r in group),
            cuts(rows),
            sum(r["Timeouts"] for r in group),
            sum(r["OtherFailures"] for r in group),
        )


def fraction(rows, live):
    sample = [r for r in rows if r["live"] == live]
    return f"{sum(bool(r['fresh']) for r in sample)}/{len(sample)}" if sample else "—"


def pictures(groups):
    for (server, mode), rows in groups.items():
        yield (
            f"`{server}-{mode}`",
            sum(r["retry_end"] != "none" for r in rows),
            sum(bool(r["fresh_on_original"]) for r in rows),
            fraction(rows, live=True),
            fraction(rows, live=False),
            sum(r["continuous_to_end"] for r in rows),
            sum(bool(r["bad_cseq"]) for r in rows),
            sum(bool(r["unmatched"]) for r in rows),
        )


def timings(groups):
    for (server, mode), rows in groups.items():
        timed = [r for r in rows if r["live"] and r["fresh"]]
        times = by_trial(timed, "recovery_ms")
        yield (
            f"`{server}-{mode}`",
            len(times),
            span(times),
            span(by_trial(timed, "lag_ms")),
            span(by_trial(timed, "stale")),
            span(by_trial(rows, "retry_ms")),
        )


def lines(directory):
    yield "# Phase 4 results by test case"
    yield ""
    yield (
        "[Results and comparisons](../phase-4.md) · [Test conditions and units](../phase-4-method.md) · "
        "[Report generator](../../../experiments/phase4/ranges.py)"
    )
    yield ""
    yield (
        "Each case has five runs. Values with brackets show the median [minimum–maximum]. Case "
        "names list the server, viewer count, and mode. The `-512` suffix marks tests that raised "
        "only the write queue limit to 512 entries."
    )
    yield ""
    for suite, name in (
        ("main", "Main tests"),
        ("buffer", "Send buffer tests"),
        ("initial", "Initial runs"),
    ):
        runs = read(directory / suite)
        yield f"## {name}"
        yield ""
        if suite == "initial":
            yield (
                "The publisher fell behind schedule in round 4 of `resume-100-normal`. These tables "
                "keep all five runs separate from the "
                "[rerun](../phase-4-method.md#initial-runs-and-rerun)."
            )
            yield ""
        yield f"[Server and load generator]({suite}/runs.csv) · [Viewer results]({suite}/viewers.csv)"
        yield ""
        yield (
            "CPU usage of 100% represents one core. RSS is in MiB. Throughput is the total RTP "
            "bitrate that normal viewers received before the drain period."
        )
        yield ""
        yield from table(
            ["Case", "CPU (%)", "Peak RSS", "Steady-state RSS", "Throughput (Mbit/s)"], resources(runs)
        )
        yield (
            "Relay latency for normal viewers is in ms. The lowest on-time rate is the smallest "
            "share of packets any viewer received within 1/30 s. Max missing is the largest "
            "number of RTP packets any one viewer missed during a single measurement window, "
            "excluding warm-up."
        )
        yield ""
        yield from table(
            ["Case", "p50", "p95", "p99", "Lowest on-time rate (%)", "Max missing"], latency(runs)
        )
        yield (
            "Each slow or stopped run restricted reads for 50 viewers. The overall delivery rate and "
            "event counts combine all five runs. The same connection can produce both a viewer "
            "disconnect and a server write timeout."
        )
        yield ""
        yield from table(
            ["Case", "Overall", "Per run (%)", "Missing", "Disconnects", "Write timeouts", "Other failures"],
            affected(runs),
        )

    groups = read_recovery(directory / "recovery")
    for (server, mode), rows in read_recovery(directory / "late").items():
        groups[server, mode + "-late"] = rows
    yield "## Video recovery"
    yield ""
    yield (
        "[Per-viewer results](recovery/viewers.csv) · [stop-late results with reads resuming 0.5 s "
        "later](late/viewers.csv) · [Decoding tests](../phase-4-method.md#decoding-tests)"
    )
    yield ""
    for folder in ("recovery", "late"):
        for rep, server, mode in quality_issues(directory / folder):
            name = mode + ("-late" if folder == "late" else "")
            yield (
                f"`{server}-{name}` failed a measurement quality check in "
                f"[round {rep}]({folder}/metadata.json). All runs appear here. "
                "Use these recovery times for reference only."
            )
            yield ""
    yield (
        "The five runs cover 250 viewer observations per slow or stopped case and 5 per planned "
        "reconnect case. The original connection column counts viewers who decoded fresh video "
        "on that connection. Live and offline show how many viewers decoded fresh video out of "
        "those tested, including after a reconnect."
    )
    yield ""
    yield (
        'The "Matched to end" column counts viewers whose frames matched the input in order '
        "from the first fresh frame to the end. Warnings count viewers with at least one `bad cseq` warning. "
        "Mismatches count viewers who decoded at least one frame absent from the input."
    )
    yield ""
    yield from table(
        ["Case", "Reconnects", "Original connection", "Live", "Offline", "Matched to end", "Warnings", "Mismatches"],
        pictures(groups),
    )
    yield (
        "Times and stale frame counts summarize the per-run medians for viewers who decoded fresh "
        "video live. Recovery starts when reads resume. Lag measures how far the first fresh frame "
        "trails the latest input at recovery. Reconnect time starts with the retry and ends with "
        "the first fresh frame on that connection. Runs with no qualifying viewers contribute no "
        "time."
    )
    yield ""
    yield from table(
        ["Case", "Runs with recovery", "Recovery (ms)", "Lag (ms)", "Stale frames", "Reconnect time (ms)"],
        timings(groups),
    )


def render(directory):
    return "\n".join(lines(directory))


if __name__ == "__main__":
    sys.stdout.write(render(Path(sys.argv[1])))
