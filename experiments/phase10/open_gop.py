"""Compare a direct H.265 decode with a late join and recovery at the same CRA."""

import argparse
import json
import re
import sys
import time
from contextlib import closing
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path.extend([str(EXPERIMENTS), str(EXPERIMENTS / "phase9")])
from phase2.fixture import GOP, listener, probe
from phase9.playback import client
from hevc_packets import capture
from host import BINARY, entries, relay, wait_for
from wire import Client

DROP = 37


def decoder(url):
    return [
        "ffmpeg", "-hide_banner", "-nostats", "-xerror", "-threads", "1", "-rtsp_transport", "tcp",
        "-i", url, "-map", "0:v", "-vf", "showinfo", "-fps_mode", "passthrough", "-f", "null", "-",
    ]


def decoded(directory, viewer, name):
    log = directory / name
    if viewer.wait(timeout=8):
        raise RuntimeError(f"decode failed in {log}")
    data = log.read_bytes()
    if b"Video: hevc" not in data or re.search(rb"Could not find ref|Error constructing|corrupt|conceal", data, re.I):
        raise RuntimeError(f"unexpected decode in {log}")
    return probe["showinfo_checksums"](data)


def reference(directory, sdp, frames):
    packets = [packet for group in frames for packet in group]
    with listener() as (sock, url), client(directory, decoder(url), log_name="direct.log") as viewer:
        connection, _ = sock.accept()
        with connection, connection.makefile("rb") as stream:
            connection.settimeout(5)
            probe["serve"](connection, stream, url, packets, sdp, max_blocks=0, timeout=8)
        hashes = decoded(directory, viewer, "direct.log")
    if len(hashes) != len(frames):
        raise RuntimeError("incomplete direct decode")
    return hashes


def wait_for_readers(directory, count, frames):
    for i in range(1, 41):
        row = wait_for(directory, "health", i)
        if int(row["viewers"]) == count and int(row["frames"]) == frames:
            return
    raise TimeoutError(f"expected {count} viewers after {frames} pictures in {directory}")


def replay(directory, port, source, frames):
    command = decoder(f"rtsp://127.0.0.1:{port}/live")
    with client(directory, command, log_name="recovery.log") as existing:
        wait_for_readers(directory, 1, 0)
        for group in frames[:DROP]:
            source.socket.sendall(b"".join(group))
        wait_for_readers(directory, 1, DROP)
        with client(directory, command, log_name="join.log") as fresh:
            wait_for_readers(directory, 2, DROP)
            for group in frames[DROP + 1:]:
                source.socket.sendall(b"".join(group))
                time.sleep(0.003)
            source.call("TEARDOWN")
            joined = decoded(directory, fresh, "join.log")
            recovered = decoded(directory, existing, "recovery.log")
    return joined, recovered


def trial(binary, directory):
    sdp, frames = capture(params="open-gop=1:bframes=3:b-adapt=0")
    full = reference(directory, sdp, frames)
    origin = directory / "origin"
    with relay(binary, origin) as (port, _), closing(Client(port)) as source:
        source.publish(sdp)
        pulls = directory / "pulls"
        pulls.write_text(f"/live {source.url}\n")
        with relay(binary, directory, "--pulls", pulls, "--health-ms", 100) as (edge, _):
            wait_for(directory, "pull_live")
            joined, recovered = replay(directory, edge, source, frames)
    [row] = entries(origin, "source_end")
    if (int(row["idr"]), int(row["cra"]), int(row["missing"])) != (1, 2, len(frames[DROP])):
        raise RuntimeError(f"unexpected random access or loss count {row}")
    if joined != full[GOP:] or recovered != full[:DROP] + full[GOP:]:
        raise RuntimeError(f"decoded frames differ in {directory}")
    return {
        "direct": len(full), "late_join": len(joined), "recovery": len(recovered), "missing_packets": len(frames[DROP]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True)
    result = trial(args.binary, args.output)
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()
