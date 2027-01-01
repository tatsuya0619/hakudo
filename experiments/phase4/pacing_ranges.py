"""Build comparison tables for each pacing pattern from the saved CSV files."""

import sys
from pathlib import Path

from cases import Case
from pacing import DIRECT
from pacing_report import check_reason, read, verdict
from ranges import span, table
from results import differences, per_viewer, values


def assessments(data):
    for label, runs in data.items():
        for ref in ("mtx1", "mtx2"):
            status, result = verdict(runs, ref)
            if not result:
                yield f"`{label}` / `{ref}`", status, "—", "—", "—", "—", "—"
                continue
            yield (
                f"`{label}` / `{ref}`",
                status,
                *(f"{result['ratios'][k]:.2%}" for k in ("peak", "increment", "cpu", "P99us")),
                result["paired"],
            )


def servers(data, n):
    for label, runs in data.items():
        for server in ("cut", "mtx1", "mtx2"):
            yield f"`{label}` / `{server}`", runs, Case(server, n)


def resources(data, n):
    for name, runs, case in servers(data, n):
        rows = runs[case]
        result = (
            name,
            span(values(rows, "cpu")),
            span(values(rows, "peak"), 2**20),
            span(values(rows, "rss"), 2**20),
        )
        if n == 1000:
            xs = [x / (999 * 1024) for x in differences(runs, case.server)]
            growth = per_viewer(runs, case.server) / 1024
            result += (f"{growth:.2f} [{min(xs):.2f}–{max(xs):.2f}]",)
        yield result


def latencies(rows, key):
    packet = key in {"P99us", "PacketP99us"}
    if any(not (r["Regular"]["Received"] if packet else r["CompleteFrames"]) for r in rows):
        return []
    return values(rows, key)


def latency(data, n):
    for name, runs, case in servers(data, n):
        keys = ("P99us", "PacketP99us", "FirstP50us", "FirstP99us", "CompleteP99us", "FromLastP99us")
        rows = runs[case]
        yield name, *(span(latencies(rows, key), 1000) for key in keys)


def delivery(data, n):
    for name, runs, case in servers(data, n):
        rows = runs[case]
        planned = n * rows[0]["InputBytes"]
        groups = [row["Regular"] for row in rows]
        complete = rows if all(r["CompleteFrames"] for r in rows) else []
        yield (
            name,
            f"{min(g['BeforeResumeBytes'] + g['LastFourBytes'] for g in groups) / planned:.5%}",
            f"{min(r['Regular']['Bytes'] - r['AfterDeadlineBytes'] for r in rows) / planned:.5%}",
            sum(g["Missing"] for g in groups),
            max(g["MaxMissing"] for g in groups),
            f"{min(g['MinOnTime'] for g in groups):.2%}",
            *(span([100 * r[k] / r["CompleteFrames"] for r in complete]) for k in ("Early", "OverPeriod")),
        )


def direct(data):
    for label, runs in data.items():
        rows = runs[DIRECT]
        yield (
            f"`{label}`",
            *(span(values(rows, k)) for k in ("GapP50us", "ReceivedGapP50us", "ReceivedGapP99us")),
            *(span(values(rows, k), 1000) for k in ("SpanP50us", "ArrivalSpanP50us", "PacketP99us")),
        )


def timing(data):
    for label, runs in data.items():
        rows = [r for group in runs.values() for r in group]
        yield (
            f"`{label}`",
            *(
                f"{max(values(rows, k)):.2f}"
                for k in (
                    "SpanErrorP50us",
                    "SpanErrorP95us",
                    "SpanErrorP99us",
                    "GapErrorP95us",
                    "GapErrorP99us",
                    "SendLagMaxUs",
                    "max_gap_ms",
                    "host_pct",
                    "load_cpu",
                )
            ),
        )


def lines(data, relay):
    yield "# All runs by packet spacing within a frame"
    yield ""
    method = (
        "See `docs/benchmarks/phase-4-pacing.md` in the repository for the method"
        if relay == "Hakudo"
        else "[Results and method](../../phase-4-pacing.md)"
    )
    yield (
        f"{method} · [Runs](runs.csv) · [Viewer results](viewers.csv) · "
        "[Direct connection](direct.csv) · [Environment and input](metadata.json)"
    )
    yield ""
    yield (
        f"`cut` uses the default {relay} settings. `mtx1` and `mtx2` use MediaMTX with parallelism "
        "set to 1 and 2, respectively. Values with brackets show the median [minimum–maximum] of "
        "five runs. Verdicts use unrounded values."
    )
    yield ""
    sizes = sorted((case.n for case in data["frame"] if case.server == "cut"), reverse=True)
    if 1000 in sizes:
        yield "## Verdicts for 1,000 viewers"
        yield ""
        yield (
            f"Each percentage is the {relay} value divided by the corresponding MediaMTX value. "
            "Paired wins count rounds in which both peak RSS and RSS growth per viewer were lower "
            f"for {relay}. Ratios are for reference only when delivery, timing, or warm-up checks "
            "prevent a verdict."
        )
        yield ""
        yield from table(
            ["Pacing / reference", "Verdict", "Peak RSS", "RSS growth", "CPU", "RTP p99", "Paired wins"],
            assessments(data),
        )
    else:
        yield (
            "The separate 500-viewer test compares delivery, latency, and resource use at that "
            "viewer count. It excludes RSS growth relative to one viewer and the targets for 1,000 "
            "viewers."
        )
        yield ""
    issues = [
        f"- In `{label}` / `{case.key}`, round {row['rep']} needs review for {reason}."
        for label, runs in data.items()
        for case, rows in runs.items()
        for row in rows
        if (reason := check_reason(row, case))
    ]
    if issues:
        yield from issues
        yield ""
    for n in sizes:
        audience = f"{n:,} {'viewer' if n == 1 else 'viewers'}"
        yield f"## Resource use for {audience}"
        yield ""
        headers = ["Pacing / relay", "CPU (%)", "Peak RSS (MiB)", "Steady-state RSS (MiB)"]
        if n == 1000:
            headers.append("RSS growth (KiB/viewer)")
            yield (
                "RSS growth per viewer is the difference in median steady-state RSS between 1,000 "
                "viewers and 1 viewer divided by 999. The range uses differences within each round."
            )
            yield ""
        yield from table(headers, resources(data, n))
        yield f"## Latency for {audience}"
        yield ""
        yield (
            "All times are in ms. RTP latency runs from the first send of a frame to each packet "
            "arrival. Per-packet latency starts at that packet's own send time. Only complete "
            "frames contribute to the last four columns. The first send starts the clock for "
            "both first packet arrival and frame completion. The last column measures the time "
            "from the last send until the viewer has every packet in the frame."
        )
        yield ""
        yield from table(
            [
                "Pacing / relay",
                "RTP p99",
                "Per-packet p99",
                "First packet p50",
                "First packet p99",
                "Frame completion p99",
                "Completion after last send p99",
            ],
            latency(data, n),
        )
        yield f"## Delivery to {audience}"
        yield ""
        yield (
            "Actual end and scheduled end show the lowest share of expected bytes received by each "
            "deadline. Missing packet counts after the drain period include the total and the "
            "maximum for one viewer in one run. The lowest on-time rate is the smallest share of "
            "packets any viewer received within one frame period of the first send."
        )
        yield ""
        yield (
            "Early arrival means the first packet arrived before the publisher sent the last. Over "
            "one period means the frame took more than 1/30 s to arrive in full. Both percentages "
            "count complete frames separately for each viewer."
        )
        yield ""
        yield from table(
            [
                "Pacing / relay",
                "Actual end",
                "Scheduled end",
                "Total missing",
                "Max missing",
                "Lowest on-time rate",
                "Early arrival (%)",
                "Over one period (%)",
            ],
            delivery(data, n),
        )
    yield "## Direct connection to one viewer"
    yield ""
    yield (
        "Gaps measure the time between consecutive RTP packets within a frame. Spans measure the "
        "time between the first and last packets of that frame."
    )
    yield ""
    yield from table(
        [
            "Pacing",
            "Send gap p50 (µs)",
            "Arrival gap p50 (µs)",
            "Arrival gap p99 (µs)",
            "Send span p50 (ms)",
            "Arrival span p50 (ms)",
            "Per-packet p99 (ms)",
        ],
        direct(data),
    )
    yield "## Timing and CPU load"
    yield ""
    count = sum(len(rows) for rows in data["frame"].values())
    yield (
        f"Each value is the maximum across {count} runs per pacing pattern. Span and gap errors are "
        "absolute differences between actual and scheduled send intervals. For `split`, the errors "
        "reflect the time spent writing packets back to back with no scheduled delay. Host CPU "
        "usage averages all cores. For the load generator, 100% represents one core."
    )
    yield ""
    yield from table(
        [
            "Pacing",
            "Span error p50 (µs)",
            "Span error p95 (µs)",
            "Span error p99 (µs)",
            "Gap error p95 (µs)",
            "Gap error p99 (µs)",
            "Send lag (µs)",
            "Sample interval (ms)",
            "Host CPU (%)",
            "Load generator CPU (%)",
        ],
        timing(data),
    )


def render(directory):
    relay, data = read(directory)
    return "\n".join(lines(data, relay))


if __name__ == "__main__":
    sys.stdout.write(render(Path(sys.argv[1])))
