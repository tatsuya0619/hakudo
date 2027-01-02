"""Measure decoded flash and beep times on a common presentation timeline."""

import json
import math
import re
from statistics import median

FPS = 30
JOIN = 2
MAX_OFFSET_MS = 80
MAX_DRIFT_MS = 1000 / FPS

# Dedicated files avoid interleaved log lines from FFplay's decoder threads.
# The center patch of avsynctest flashes white for one frame every second.
VIDEO = "crop=64:32:288:144,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=video.log"
# Frame metadata excludes the synthetic silence_end printed to stderr at EOF.
AUDIO = (
    "silencedetect=n=-30dB:d=0.1,"
    "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Number_of_samples,"
    "ametadata=print:file=audio.log"
)


def frames(path, period, *, zero_at_join=False):
    """Read frame metadata and reject missing frames even between markers."""
    n, pts, tags = -1, None, {}
    with path.open() as stream:
        for line in stream:
            if line.startswith("frame:"):
                if n >= 0:
                    yield n, pts, tags
                number, _, timestamp = line.split()
                n += 1
                if int(number.removeprefix("frame:")) != n:
                    raise ValueError(f"unexpected {path.name} frame number at {n}")
                raw = timestamp.removeprefix("pts_time:")
                # At the join FFmpeg can report zero for the IDR that FFplay marks NOPTS.
                boundary = raw == "NOPTS" or (zero_at_join and raw == "0")
                current = None if n == 0 and boundary else float(raw)
                if current is not None and not math.isfinite(current):
                    raise ValueError(f"invalid timestamp at {path.name} frame {n}")
                if pts is not None and abs(current - pts - period) > 0.005:
                    raise ValueError(f"timestamp gap at {path.name} frame {n} ({pts} to {current})")
                pts, tags = current, {}
            else:
                key, value = line.strip().split("=", 1)
                tags[key] = float(value)
    if n >= 0:
        yield n, pts, tags


def summarize(flashes, beeps, *, save=None):
    if len(flashes) < 5 or len(beeps) not in (len(flashes), len(flashes) + 1):
        raise ValueError(f"unpaired markers ({len(flashes)} interior flashes, {len(beeps)} beeps)")
    if len(beeps) > len(flashes) and abs(round(1_000_000 * (beeps[0] - flashes[0] + 1))) > 1000 * MAX_OFFSET_MS:
        raise ValueError("unexpected tone before the first complete flash")
    # FFmpeg prints times to microseconds. Compare at that precision even at the 80 ms limit.
    offsets = [round(1_000_000 * (a - v)) for v, a in zip(flashes, beeps[-len(flashes):], strict=True)]
    return summarize_offsets(offsets, save=save)


def summarize_offsets(offsets, *, save=None):
    """Use integer microseconds until reporting so even windows retain half-microsecond medians."""
    peak = max(offsets, key=abs) / 1000
    if abs(peak) > MAX_OFFSET_MS:
        raise ValueError(f"decoded A/V offset exceeds {MAX_OFFSET_MS} ms: {peak:.3f} ms")
    window = min(60, len(offsets) // 2)
    first, last = median(offsets[:window]), median(offsets[-window:])
    drift = (last - first) / 1000
    if abs(drift) > MAX_DRIFT_MS:
        raise ValueError(f"decoded A/V drift exceeds one frame: {drift:.3f} ms")
    bins = {}
    for second, value in enumerate(offsets, start=JOIN + 1):
        bins.setdefault(second // 60, []).append(value)
    if save is not None:
        rows = [json.dumps(values) for values in bins.values()]
        save.write_text("[\n  " + ",\n  ".join(rows) + "\n]\n")
    return {
        "pairs": len(offsets),
        "median_ms": median(offsets) / 1000,
        "max_abs_ms": abs(peak),
        "drift_window_pairs": window,
        "drift_ms": drift,
        "first_window_median_ms": first / 1000,
        "last_window_median_ms": last / 1000,
        "minutes": [
            {
                "source_minute": minute,
                "pairs": len(values),
                "median_ms": median(values) / 1000,
                "max_abs_ms": max(map(abs, values)) / 1000,
            }
            for minute, values in bins.items()
        ],
    }


def analyze(directory, duration, rate, mono, *, viewer="ffplay"):
    video, audio = 0, 0
    flashes, beeps = [], []
    for n, pts, tags in frames(directory / "video.log", 1 / FPS, zero_at_join=viewer == "ffmpeg"):
        if (tags["lavfi.signalstats.YAVG"] > 128) != (n % FPS == 0):
            raise ValueError(f"unexpected flash pattern at frame {n}")
        if n and n % FPS == 0:
            flashes.append(pts)
        video += 1
    if video != (duration - JOIN) * FPS:
        raise ValueError(f"unexpected decoded video frame count: {video}")

    for n, _, tags in frames(directory / "audio.log", 1024 / rate):
        if tags["lavfi.astats.Overall.Number_of_samples"] != 1024:
            raise ValueError(f"incomplete decoded AAC frame {n}")
        if "lavfi.silence_end" in tags:
            beeps.append(tags["lavfi.silence_end"])
        audio += 1
    # FFmpeg aggregates AAC frames into packets and can leave the final packet buffered.
    if abs(audio * 1024 / rate - (duration - JOIN)) > 1:
        raise ValueError(f"unexpected decoded audio frame count: {audio}")

    layout = "mono" if mono else "stereo"
    log = (directory / f"{viewer}.log").read_text(errors="replace")
    if "Video: h264" not in log or f"Audio: aac (LC), {rate} Hz, {layout}" not in log:
        raise ValueError(f"unexpected {viewer} streams")
    clocks = sorted(abs(float(v)) for v in re.findall(r"A-V:\s*([-+]?\d+\.\d+)", log))
    return {
        "video_frames": video,
        "audio_frames": audio,
        "clock_samples": len(clocks),
        "clock_p95_abs_ms": round(1000 * clocks[math.ceil(0.95 * len(clocks)) - 1]) if clocks else None,
        "clock_max_abs_ms": round(1000 * clocks[-1]) if clocks else None,
        "audio_minus_video": summarize(flashes, beeps, save=directory / "offsets-us.json"),
    }
