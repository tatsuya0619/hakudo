"""Report the initial Phase 5 comparison and its rerun separately using the Phase 4 method."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase4"))
import ranges
from results import delivered, quality, read


def resources(runs):
    for trials, row in zip(runs.values(), ranges.resources(runs), strict=True):
        count = sum(delivered(r) and quality(r) for r in trials)
        yield (*row, f"{count}/{len(trials)}")


def lines(directory):
    yield "# Phase 5 comparison by test case"
    yield ""
    yield (
        "[Results and reasons for inconclusive verdicts](../phase-5-comparison.md) · "
        "[Method](../phase-4-method.md) · [Report generator](../../../experiments/phase5/comparison.py)"
    )
    yield ""
    yield (
        "Each case has five runs. Values with brackets show the median [minimum–maximum]. Case "
        "names list the server, viewer count, and mode. The `-512` suffix marks tests that raised "
        "only the write queue limit to 512 entries."
    )
    yield ""
    for folder, name in (("initial", "Initial runs"), ("comparison", "Rerun")):
        runs = read(directory / folder)
        yield f"## {name}"
        yield ""
        yield (
            f"[Environment]({folder}/metadata.json) · [Server and load generator]({folder}/runs.csv) "
            f"· [Viewer results]({folder}/viewers.csv)"
        )
        yield ""
        yield (
            "Valid runs passed both the delivery and measurement checks for normal viewers. The "
            "checks include drops during warm-up. The tables include every run."
        )
        yield ""
        yield (
            "CPU usage of 100% represents one core. RSS is in MiB. Throughput is the total RTP "
            "bitrate that normal viewers received before the drain period."
        )
        yield ""
        yield from ranges.table(
            ["Case", "CPU (%)", "Peak RSS", "Steady-state RSS", "Throughput (Mbit/s)", "Valid runs"],
            resources(runs),
        )
        yield (
            "Relay latency for normal viewers is in ms. The lowest on-time rate is the smallest "
            "share of packets any viewer received within 1/30 s. Max missing is the largest "
            "number of RTP packets any one viewer missed during a single measurement window, "
            "excluding warm-up."
        )
        yield ""
        yield from ranges.table(
            ["Case", "p50", "p95", "p99", "Lowest on-time rate (%)", "Max missing"], ranges.latency(runs)
        )
        yield (
            "Each slow or stopped run restricted reads for 50 viewers. The overall delivery rate and "
            "event counts combine all five runs. The same connection can produce both a viewer "
            "disconnect and a server write timeout."
        )
        yield ""
        yield from ranges.table(
            ["Case", "Overall", "Per run (%)", "Missing", "Disconnects", "Write timeouts", "Other failures"],
            ranges.affected(runs),
        )


def render(directory):
    return "\n".join(lines(directory))


if __name__ == "__main__":
    sys.stdout.write(render(Path(sys.argv[1])))
