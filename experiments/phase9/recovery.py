"""Drop one AAC and one H.264 RTP packet and decode across recovery and a new PLAY."""

import argparse
import json
import re
import socket
import time
from contextlib import closing
from pathlib import Path

from playback import BINARY, client, encoder, entries, relay, wait_for
from probe import capture
from sync_markers import AUDIO, FPS, MAX_OFFSET_MS, VIDEO
from wire import Client

DURATION = 18
REPLAY_FPS = 100


def split(blocks):
    """Divide at seconds 1 and 11, both halfway through a GOP."""
    before, first, last = [], [], []
    frames = aus = 0
    dropped = set()
    for packet in blocks:
        group = before if frames < FPS else first if frames < 11 * FPS else last
        channel = packet[1]
        if channel == 2:
            # With muxdelay=0 each packet holds one 1,024-sample AAC access unit.
            if packet[16:18] != b"\x00\x10" or not packet[5] & 128:
                raise ValueError("expected one complete AAC unit per packet")
            aus += 1
            if aus == 2 + (3 * 48000) // 1024:  # 1-based index plus one AAC priming frame.
                if len(packet) < 100:
                    raise ValueError("expected an audible AAC packet")
                dropped.add("aac")
                continue
        elif channel == 0:
            if frames == 6 * FPS and packet[16] & 31 == 28 and packet[17] == 5 and "idr" not in dropped:
                dropped.add("idr")
                continue
            frames += int(bool(packet[5] & 128))
        group.append(packet)
    if frames != DURATION * FPS or dropped != {"aac", "idr"}:
        raise ValueError("unexpected source frame count or missing loss site")
    return before, first, last


def send(source, packets):
    start = time.monotonic()
    pictures = 0
    for packet in packets:
        source.socket.sendall(packet)
        if packet[1] == 0 and packet[5] & 128:
            pictures += 1
            remaining = start + pictures / REPLAY_FPS - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)


def decode(directory, source, packets, *, reconnect):
    path = directory / ("reconnect" if reconnect else "loss")
    path.mkdir()
    command = [
        "ffmpeg", "-hide_banner", "-rtsp_transport", "tcp", "-analyzeduration", "300000",
        "-threads", "1", "-i", source.url, "-map", "0:v", "-map", "0:a",
        "-vf", VIDEO, "-af", AUDIO, "-fps_mode", "passthrough",
        *([] if reconnect else ["-t", "7.5"]), "-f", "null", "-",
    ]
    with client(path, command) as viewer:
        wait_for(directory, "accepted", 3 if reconnect else 2)
        count = len(entries(directory, "health"))
        for index in range(count + 1, count + 31):
            if wait_for(directory, "health", index)["viewers"] == "1":
                break
        else:
            raise TimeoutError(f"viewer did not reach PLAY in {path}")
        send(source, packets)
        if reconnect:
            source.socket.shutdown(socket.SHUT_WR)
        if viewer.wait(timeout=6):
            raise RuntimeError(f"failed decode in {path}")
    wait_for(directory, "closed", 2 if reconnect else 1)
    return path


def verify(path, *, reconnect):
    video = (path / "video.log").read_text()
    audio = (path / "audio.log").read_text()
    flashes = {
        int(n): float(pts)
        for n, pts, y in re.findall(r"frame:(\d+).*?pts_time:(\S+)\nlavfi.signalstats.YAVG=(\S+)", video)
        if int(n) and float(y) > 128
    }
    seconds = [13, 14, 15, 16, 17] if reconnect else [3, 4, 5, 8, 9]
    if list(flashes) != [i * FPS for i in range(1, 6)]:
        raise ValueError(f"unexpected decoded flashes in {path}: {flashes}")
    origin = flashes[FPS] - seconds[0]
    beeps = [float(t) for t in re.findall(r"lavfi.silence_end=(\S+)", audio)]
    pairs = {}
    for second, pts in zip(seconds, flashes.values(), strict=True):
        if abs(pts - origin - second) > 0.005:
            raise ValueError(f"unexpected video time at source second {second}")
        if second in (3, 8):
            continue
        matches = [1000 * (t - pts) for t in beeps if abs(1000 * (t - pts)) <= MAX_OFFSET_MS]
        if len(matches) != 1:
            raise ValueError(f"expected one matched beep at source second {second} in {path}")
        pairs[second] = round(matches[0], 3)

    audio_pts = [float(t) for t in re.findall(r"pts_time:(\S+)", audio) if t != "NOPTS"]
    if not reconnect:
        early = [t - origin for t in audio_pts if t - origin < 6]
        period = 1024 / 48000
        losses = []
        for a, b in zip(early, early[1:]):
            if abs(b - a - period) <= 0.005:
                continue
            if abs(b - a - 2 * period) > 0.005:
                raise ValueError(f"unexpected audio gap from {a} to {b}")
            losses.append(a + period)
        if len(losses) != 1 or abs(losses[0] - 3) > period:
            raise ValueError(f"expected one missing audio unit near 3 s, got {losses}")
        if any(6.1 < t - origin < 7.9 for t in audio_pts):
            raise ValueError("audio reached the viewer while it was waiting for the next IDR")
    recovered = audio_pts if reconnect else [t for t in audio_pts if t - origin >= 8]
    if len(recovered) < 46 or any(
        abs(b - a - 1024 / 48000) > 0.005 for a, b in zip(recovered, recovered[1:])
    ):
        raise ValueError(f"expected continuous decoded AAC after recovery in {path}")
    count = video.count("frame:")
    if reconnect and count != 6 * FPS:
        raise ValueError(f"expected six seconds of fresh video, decoded {count} frames")
    return {"video_frames": count, "audio_frames": len(audio_pts), "audio_minus_video_ms": pairs}


def trial(binary, directory):
    sdp, blocks = capture(directory, [
        *encoder(DURATION, 48000), "-bf", "0", "-muxdelay", "0",
        "-f", "rtsp", "-rtsp_transport", "tcp",
    ])
    before, first, last = split(blocks)
    with relay(binary, directory, "--health-ms", 100) as (port, _), closing(Client(port)) as source:
        source.call("ANNOUNCE", body=sdp)
        source.setup(True)
        fields = 'Transport: RTP/AVP/TCP;unicast;interleaved=2-3;mode="RECORD"\r\n'
        source.call("SETUP", track="/streamid=1", fields=fields)
        source.call("RECORD")
        send(source, before)
        loss = decode(directory, source, first, reconnect=False)
        reconnect = decode(directory, source, last, reconnect=True)
        wait_for(directory, "idle")
    [publication] = entries(directory, "source_end")
    closed = entries(directory, "closed")
    viewers = [r for r in closed if r["state"] == "Stage.Playing"]
    if len(viewers) != 2 or any(v["gen"] != publication["gen"] for v in viewers):
        sessions = [(r["state"], r["gen"], r["reason"]) for r in closed]
        raise ValueError(f"expected two successive views of the same publication, got {sessions}")
    if publication["missing"] != "1" or publication["audio_missing"] != "1":
        raise ValueError("expected exactly one ingress loss on each track")
    if viewers[1]["reason"] != "source_end" or any(int(v["skipped"]) or int(v["audio_skipped"]) for v in viewers):
        raise ValueError("unexpected viewer interruption or queue drops")
    return {"loss": verify(loss, reconnect=False), "reconnect": verify(reconnect, reconnect=True)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    result = trial(args.binary, args.output)
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()
