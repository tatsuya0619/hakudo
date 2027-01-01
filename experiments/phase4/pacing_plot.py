"""Plot median latency and the range across runs for evenly spaced packets."""

import math
import sys
from pathlib import Path
from statistics import median

from cases import Case
from pacing import PATTERNS
from pacing_ranges import latencies
from pacing_report import check_reason, read

SERIES = ("cut", "mtx1", "mtx2")
PANELS = {
    "P99us": "First send to each RTP arrival · p99",
    "PacketP99us": "Per-packet relay latency · p99",
    "FirstP50us": "Time to first packet · p50",
    "CompleteP99us": "Frame completion time · p99",
}


def point(server, x, y, hollow=False):
    shape = {
        "cut": '<circle r="5"/>',
        "mtx1": '<rect x="-4" y="-4" width="8" height="8"/>',
        "mtx2": '<path d="M0 -5.5L5.5 0 0 5.5 -5.5 0Z"/>',
    }[server]
    classes = server + (" hollow" if hollow else "")
    return f'<g transform="translate({x} {y:.2f})" class="{classes}">{shape}</g>'


def panel(data, key, title, n):
    observations = []
    for label, (pattern, ms) in PATTERNS.items():
        if pattern != "even":
            continue
        x = 85 + ms * 13
        yield f'<text x="{x}" y="276" text-anchor="middle">{ms}</text>'
        for i, server in enumerate(SERIES):
            case = Case(server, n)
            rows = data[label][case]
            xs = [v / 1000 for v in latencies(rows, key)]
            if not xs:
                continue
            observations.append((server, x + (i - 1) * 13, xs, any(check_reason(r, case) for r in rows)))

    highest = max((max(xs) for _, _, xs, _ in observations), default=0)
    step = max(10, math.ceil(highest / 25) * 5)
    cap = max(4, math.ceil(highest / step)) * step

    def height(ms):
        return 250 - ms * 205 / cap

    yield f'<text class="title" x="53" y="19">{title} (ms)</text>'
    for tick in range(0, cap + 1, step):
        y = height(tick)
        yield f'<path class="grid" d="M52 {y:.2f}h456"/>'
        yield f'<text x="42" y="{y + 5:.2f}" text-anchor="end">{tick}</text>'
    yield f'<path class="period" d="M52 {height(1000 / 30):.2f}h456"/>'
    for server, x, xs, flag in observations:
        yield f'<path class="{server}" d="M{x} {height(min(xs)):.2f}V{height(max(xs)):.2f}"/>'
        yield point(server, x, height(median(xs)), flag)


def lines(data, relay):
    n = max(case.n for case in data["frame"])
    yield '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 760" role="img" aria-labelledby="title description">'
    yield f'<title id="title">Relay latency by send span for {n:,} viewers</title>'
    yield (
        '<desc id="description">The horizontal axis shows the send span within each frame. '
        'The plots show medians and ranges for three configurations. '
        'See the accompanying tables for values and verdicts.</desc>'
    )
    yield """<style>
.bg { fill: white }
text { font: 16px -apple-system, sans-serif; fill: #435160 }
.title { font-size: 19px; font-weight: 600; fill: #182638 }
.grid { stroke: #dce3eb }
.period { stroke: #737a87; stroke-width: 1.5; stroke-dasharray: 5 5 }
.cut { color: #007463 }
.mtx1 { color: #3457bc }
.mtx2 { color: #b9540e }
.cut, .mtx1, .mtx2 { stroke: currentColor; stroke-width: 2; fill: currentColor }
.hollow { fill: white }
@media (prefers-color-scheme:dark) {
.bg, .hollow { fill: #121b28 }
text, .title { fill: #e2e9ef }
.grid { stroke: #354355 }
.period { stroke: #acb7c6 }
.cut { color: #60dabe }
.mtx1 { color: #91b5ff }
.mtx2 { color: #ffaa66 }
}
</style>"""
    yield '<rect class="bg" width="1080" height="760"/>'
    labels = (relay, "MediaMTX (1)", "MediaMTX (2)")
    for server, label, x in zip(SERIES, labels, (55, 200, 413), strict=True):
        yield point(server, x, 36)
        yield f'<text class="title" x="{x + 14}" y="43">{label}</text>'
    yield '<path class="period" d="M631 36h45"/>'
    yield '<text x="686" y="42">33.33 ms at 30 fps</text>'
    yield f'<text class="title" x="1020" y="43" text-anchor="end">{n:,} viewers</text>'
    for i, (key, title) in enumerate(PANELS.items()):
        yield f'<g transform="translate({14 + (i % 2) * 524} {83 + (i // 2) * 315})">'
        yield from panel(data, key, title, n)
        yield "</g>"
    yield (
        '<text x="540" y="718" text-anchor="middle">'
        'The x-axis shows the time between the first and last sends per frame (ms). '
        'At 0, the publisher sends packets back to back.</text>'
    )
    yield (
        '<text x="540" y="744" text-anchor="middle">'
        'Points show the median of 5 runs. Bars show the full range. '
        'Hollow points flag runs to review at this viewer count.</text>'
    )
    yield "</svg>"


def render(directory):
    relay, data = read(directory)
    return "\n".join(lines(data, relay)) + "\n"


if __name__ == "__main__":
    sys.stdout.write(render(Path(sys.argv[1])))
