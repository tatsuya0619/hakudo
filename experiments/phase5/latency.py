"""Plot RTP relay latency in five-minute windows after warm-up."""

import argparse
import math
from pathlib import Path

from criteria import HERE, read


def draw(rows):
    if [(w["start_s"], w["end_s"]) for w in rows] != [(i, i + 300) for i in range(300, 7500, 300)]:
        raise ValueError("expected 24 consecutive windows after warmup")
    if any(w["p99_us"] < 0 or w["p99_us"] > 100_000 for w in rows):
        raise ValueError("unavailable or out-of-range p99")
    ymax = max(40, math.ceil(max(w["max_delay_ns"] for w in rows) / 10_000_000) * 10)

    def y(ms):
        return 318 - 240 * ms / ymax

    yield """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 380" role="img" aria-labelledby="title desc">
<title id="title">RTP relay latency for 1,000 normal viewers</title>
<desc id="desc">The chart shows p99 and maximum latency in 5-minute windows over 2 hours after a 5-minute warm-up. The dashed line marks one frame period at 30 fps.</desc>
<style>
text {font: 16px sans-serif; fill:#24374a}
.title {font-size:20px; font-weight:600}
.bg {fill:#ffffff}
.grid {stroke:#d6dfe6}
.limit {stroke:#a04422; stroke-width:1.5; stroke-dasharray:6 4}
.p99 {color:#007566}
.peak {color:#455ab1}
@media(prefers-color-scheme: dark){
text {fill:#e4edf7}
.bg {fill:#101c2b}
.grid {stroke:#37465b}
.limit {stroke:#fbb698}
.p99 {color:#55dabe}
.peak {color:#a8baff}
}
</style>
<rect class="bg" width="900" height="380"/>
<text x="24" y="35" class="title">Relay latency for 1,000 viewers</text>
<text x="56" y="60" text-anchor="end">ms</text>
<path d="M615 28h34" class="limit"/>
<text x="660" y="34">One frame (33.33 ms)</text>"""
    for n in range(5):
        tick = ymax * n / 4
        yield f'<path class="grid" d="M68 {y(tick):g}h792"/>'
        yield f'<text x="55" y="{y(tick) + 5:g}" text-anchor="end">{tick:g}</text>'
    for n in range(9):
        yield f'<text x="{68 + n * 99}" y="346" text-anchor="middle">{15 * n}</text>'
    yield '<text x="464" y="372" text-anchor="middle">Minutes after warm-up, in 5-minute windows</text>'
    yield f'<path class="limit" d="M68 {y(1000 / 30):.2f}h792"/>'
    for key, scale, css, name, x in (
        ("p99_us", 1000, "p99", "p99", 410),
        ("max_delay_ns", 1_000_000, "peak", "Maximum", 503),
    ):
        points = [(84.5 + i * 33, y(w[key] / scale)) for i, w in enumerate(rows)]
        coords = " ".join(f"{a},{b:.2f}" for a, b in points)
        yield f'<g class="{css}" fill="currentColor">'
        yield f'<polyline fill="none" stroke="currentColor" stroke-width="2.5" points="{coords}"/>'
        for a, b in [*points, (x, 28)]:
            if css == "p99":
                yield f'<circle cx="{a}" cy="{b:.2f}" r="4"/>'
            else:
                yield f'<rect x="{a - 3.5}" y="{b - 3.5:.2f}" width="7" height="7"/>'
        yield f'</g><text x="{x + 13}" y="34">{name}</text>'
    yield "</svg>"


def render(directory):
    data, tables = read(directory)
    warm = data["trials"]["steady"]["warmup"]
    rows = [w for w in tables["windows"]["steady"] if w["start_s"] >= warm]
    return "\n".join(draw(rows)) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=HERE / "phase-5")
    args = parser.parse_args()
    print(render(args.directory), end="")
