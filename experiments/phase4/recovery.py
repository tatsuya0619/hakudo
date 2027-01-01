"""Test recovery separately. Have FFmpeg decode RTP for every viewer with slow or stopped reads."""

import argparse
import bisect
import hashlib
import itertools
import json
import select
import shutil
import socket
import struct
import subprocess
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Barrier

from cases import HERE, MODES, ROUNDS, SEND_BUFFERS, SERVERS, Case, report
from measure import BINARY, fixture, macos, run, save, server, sha, sources
from wire import Client

FPS, GOP, FRAMES = fixture.FPS, fixture.GOP, fixture.FRAMES
FIRST_SEQ = 64000
RETRY = 0.100
clock = time.monotonic


def wait_until(at):
    time.sleep(max(0, at - clock()))


def stream(path):
    data = bytearray(path.read_bytes())
    frames, packets = [], []
    off = start = 0
    while off < len(data):
        end = off + 4 + struct.unpack_from("!H", data, off + 2)[0]
        struct.pack_into(
            "!HI",
            data,
            off + 6,
            (FIRST_SEQ + len(packets)) & 65535,
            (0xFFF00000 + len(frames) * 3000) & 0xFFFFFFFF,
        )
        packets.append((len(frames), bytes(data[off + 4 : end])))
        if data[off + 5] & 128:
            frames.append(bytes(data[start:end]))
            start = end
        off = end
    if len(frames) != FRAMES or start != len(data):
        raise ValueError("wrong frame count")
    return frames, packets


def start(peer, sdp=None):
    if sdp:
        peer.call("ANNOUNCE", body=sdp)
    else:
        _, desc = peer.call("DESCRIBE", fields="Accept: application/sdp\r\n")
    transport = "Transport: RTP/AVP/TCP;unicast;interleaved=0-1" + (";mode=record" if sdp else "")
    reply, _ = peer.call("SETUP", track="/streamid=0" if sdp else "/trackID=0", fields=transport + "\r\n")
    session = reply["session"].split(";")[0]
    if not session or "interleaved=0-1" not in reply["transport"].split(";"):
        raise ValueError("unexpected session or transport")
    headers, _ = peer.call("RECORD" if sdp else "PLAY", track="" if sdp else "/", session=session)
    if "session" in headers and headers["session"].split(";")[0] != session:
        raise ValueError("session changed")
    if not sdp:
        params = dict(p.split("=", 1) for p in reply["transport"].split(";") if "=" in p)
        peer.ssrc = int(params["ssrc"], 16)
        return desc


def hashes(pipe, decoded):
    for line in pipe:
        if not line.startswith(b"#"):
            digest = bytes.fromhex(line.rsplit(b",", 1)[1].strip().decode())
            if len(digest) != 32:
                raise ValueError("expected SHA-256")
            decoded.append((clock(), digest))


@contextmanager
def decoder(sdp, path, decoded, errors):
    with fixture.listener() as (listener, url), path.open("wb") as log:
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-nostdin",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            "-rtsp_transport",
            "tcp",
            "-timeout",
            "30000000",
            "-analyzeduration",
            "1",
            "-probesize",
            "32",
            "-i",
            url,
            "-an",
            "-fps_mode",
            "passthrough",
            "-threads",
            "1",
            "-f",
            "framehash",
            "-hash",
            "sha256",
            "-flush_packets",
            "1",
            "pipe:1",
        ]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=log) as proc, ThreadPoolExecutor(1) as pool:
            reader = pool.submit(hashes, proc.stdout, decoded)
            try:
                dest, _ = listener.accept()
                with dest, dest.makefile("rb") as src:
                    dest.settimeout(5)
                    dest.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    fixture.probe["serve"](dest, src, url, [], sdp, 0, 5)
                    yield dest
                    dest.shutdown(socket.SHUT_WR)
                    code = proc.wait(timeout=8)
                reader.result(timeout=2)
                if code:
                    errors.append(code)
            finally:
                if proc.poll() is None:
                    proc.kill()


def reference(frames, sdp, path):
    rows = []
    errors = []
    with decoder(sdp, path, rows, errors) as dest:
        for frame in frames:
            dest.sendall(frame)
    index = {digest: i for i, (_, digest) in enumerate(rows)}
    if errors or len(index) != FRAMES or len(rows) != FRAMES:
        raise ValueError(f"direct decoding did not yield {FRAMES} distinct pictures")
    return index


def publish(peer, frames, t0, mode):
    times, ticks = [], []
    first = 7 if mode == "planned" else 20
    for i, frame in enumerate(frames):
        wait_until(t0 + i / FPS)
        if first * FPS <= i <= (first + 4) * FPS and i % FPS == 0:
            ticks.append(macos.host())
        times.append(clock())
        peer.socket.sendall(frame)
    if first + 4 == FRAMES // FPS:
        wait_until(t0 + first + 4)
        ticks.append(macos.host())
    return times, [macos.busy(a, b) for a, b in itertools.pairwise(ticks)]


def build_viewers(dest):
    files = [HERE / "viewers.go", *(run.HERE / f for f in ("rtsp.go", "stream.go", "reader.go"))]
    for path in files:
        shutil.copy(path, dest)
    names = [p.name for p in files]
    subprocess.run(["go", "vet", *names], check=True, cwd=dest)
    run.build_go(dest, "viewers", *names)


@contextmanager
def background(work, addr, mode):
    if mode == "planned":
        yield None
        return
    with subprocess.Popen(
        [work / "viewers", addr],
        cwd=work,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={"GOMAXPROCS": "14"},
    ) as child:
        try:
            if not select.select([child.stdout], [], [], 12)[0] or child.stdout.readline() != b"READY\n":
                raise RuntimeError("viewer setup failed")
            yield child
        finally:
            run.terminate(child)


def receive(peer, send, packets, t0, mode, timing, received, resume_after=20):
    previous = -1
    resume_at = t0 + resume_after
    deadline = t0 + 26
    while clock() < deadline:
        if "pause" in timing and "resume" not in timing and clock() >= resume_at:
            timing["resume"] = clock()
        try:
            peer.socket.settimeout(max(0.001, deadline - clock()))
            head = peer.file.read(4)
            if len(head) != 4:
                return "cut"
            size = int.from_bytes(head[2:], "big")
            data = peer.file.read(size)
            if len(data) != size:
                return "cut"
        except TimeoutError:
            return "deadline"
        except ConnectionResetError:
            return "cut"
        finally:
            if "pause" in timing and "resume" not in timing and clock() >= resume_at:
                timing["resume"] = resume_at
        if clock() > deadline:
            return "deadline"
        if head[0] != 36 or head[1] > 1:
            raise ValueError("bad interleaving")
        if head[1]:
            continue
        seq = (int.from_bytes(data[2:4], "big") - FIRST_SEQ) & 65535
        frame, src = packets[seq]
        if seq <= previous or data != src[:8] + peer.ssrc.to_bytes(4, "big") + src[12:]:
            raise ValueError(f"unexpected RTP at {seq}")
        previous = seq
        received.append(seq)
        send(head + data)
        if seq == len(packets) - 1:
            return "end"
        if mode == "planned" and frame == 6 * FPS - 1 and data[1] & 128:
            return "planned"
        if mode in MODES and frame == 4 * FPS - 1 and data[1] & 128:
            timing["pause"] = clock()
            timing["rcvbuf"] = peer.socket.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
        if "pause" in timing and "resume" not in timing:
            until = resume_at
            if mode == "slow":
                until = min(until, clock() + (4 + size) / 32768)
            wait_until(until)
            if clock() >= resume_at:
                timing["resume"] = clock()
    return "deadline"


@dataclass
class Capture:
    sdp: bytes
    received: list = field(default_factory=list)
    wire: bytearray = field(default_factory=bytearray)
    decoded: list = field(default_factory=list)

    def sink(self, live, stack, path, errors):
        if live:
            return stack.enter_context(decoder(self.sdp, path, self.decoded, errors)).sendall
        return self.wire.extend

    def replay(self, path, errors):
        if self.wire:
            with decoder(self.sdp, path, self.decoded, errors) as dest:
                dest.sendall(self.wire)
            self.wire.clear()


def watch(port, path, mode, packets, ready, begin, live, resume_after):
    timing, errors = {}, []
    retried = Capture(b"")
    with ExitStack() as decoders:
        with closing(Client(port)) as peer:
            initial = Capture(start(peer))
            send = initial.sink(live, decoders, path / "first.log", errors)
            ready.wait()
            t0 = begin.result(timeout=3)
            reason = receive(peer, send, packets, t0, mode, timing, initial.received, resume_after)
            ended = clock()
        if mode == "planned" and reason != "planned":
            raise ValueError("planned disconnection failed")
        if mode in MODES and "pause" not in timing:
            raise ValueError("interrupted before slowdown")
        retry = "none"
        if reason in ("planned", "cut"):
            timing["disconnected"] = ended
        if reason in ("planned", "cut") and ended < t0 + 26:
            if "resume" not in timing:
                wait_until(t0 + (7.25 if mode == "planned" else resume_after))
                timing["resume"] = clock()
            if reason == "cut":
                wait_until(max(ended, timing["resume"]) + RETRY)
            timing["retry"] = clock()
            with ExitStack() as session:
                try:
                    peer = session.enter_context(closing(Client(port)))
                    desc = start(peer)
                except (OSError, ValueError, KeyError):
                    retry = "play_failed"
                else:
                    timing["play"] = clock()
                    retried = Capture(desc)
                    send = retried.sink(live, decoders, path / "retry.log", errors)
                    retry = receive(peer, send, packets, t0, "normal", timing, retried.received)
    if "resume" not in timing:
        raise ValueError("did not observe read resumption")
    return timing, reason, retry, errors, initial, retried, live


def evaluate(sent, verified, resume, deadline, live=True):
    fresh = [
        (at, n) for at, n in verified if n is not None and (not live or at <= deadline) and sent[n] >= resume
    ]
    result = {
        "first_eligible": bisect.bisect_left(sent, resume),
        "fresh": len(fresh),
        "stale": -1,
        "first": -1,
        "latest": -1,
        "recovery_ms": -1,
        "lag_ms": -1,
        "continuous_to_end": False,
    }
    if live:
        result["stale"] = sum(
            resume <= at <= deadline and n is not None and sent[n] < resume for at, n in verified
        )
    if fresh:
        at, n = fresh[0]
        result["first"] = n
        result["continuous_to_end"] = [i for _, i in fresh] == list(range(n, FRAMES))
        if not live:
            return result
        latest = bisect.bisect_right(sent, at) - 1
        if n > latest:
            raise ValueError("picture precedes input")
        result.update(
            latest=latest,
            recovery_ms=(at - resume) * 1000,
            lag_ms=(latest - n) * 1000 / FPS,
        )
    return result


def summarize(path, result, index, packets, sent, t0):
    timing, reason, retry, errors, initial, retried, live = result
    if not live:
        initial.replay(path / "first.log", errors)
        retried.replay(path / "retry.log", errors)
    decoded, second = initial.decoded, retried.decoded
    if not decoded or index.get(decoded[0][1]) != 0 or (live and decoded[0][0] >= t0 + 4):
        raise ValueError("no verified warmup")
    first = [(at, index.get(digest)) for at, digest in decoded]
    other = [(at, index.get(digest)) for at, digest in second]
    time_fields = {
        key + "_s": timing[key] - t0 if key in timing else -1
        for key in ("pause", "resume", "disconnected", "retry", "play")
    }
    save(
        path / "trace.json",
        {
            "clock": time_fields,
            "initial": initial.received,
            "retried": retried.received,
            "decoder_errors": errors,
            "first": [[at - t0 if live else None, n] for at, n in first],
            "second": [[at - t0 if live else None, n] for at, n in other],
        },
    )
    # Keep recoveries before disconnect. Exclude frames that the old FFmpeg process emitted on shutdown.
    cutoff = timing.get("disconnected", t0 + 26)
    original = [(at, n) for at, n in first if not live or at <= cutoff]
    row = evaluate(sent, original + other, timing["resume"], t0 + 26, live)
    row["fresh_on_original"] = evaluate(sent, original, timing["resume"], t0 + 26, live)["fresh"]
    row["retry_ms"] = -1
    if live and "play" in timing:
        row["retry_ms"] = evaluate(sent, other, timing["retry"], t0 + 26)["recovery_ms"]
    row.update(
        time_fields,
        live=int(live),
        first_end=reason,
        retry_end=retry,
        pause_rcvbuf=timing.get("rcvbuf", -1),
        max_gap=max((b - a - 1 for a, b in itertools.pairwise(initial.received)), default=0),
        bad_cseq=sum(p.read_bytes().count(b"bad cseq") for p in path.glob("*.log")),
        decoder_errors=len(errors),
        decoded=len(first) + len(other),
        unmatched=sum(i is None for _, i in first + other),
        retry_unmatched=sum(i is None for _, i in other),
        planned_idr=-1,
        idr_missing=-1,
    )
    if reason == "planned" and "play" in timing:
        key = next(n for n in range(0, FRAMES, GOP) if sent[n] >= timing["play"])
        start_seq = next(i for i, (n, _) in enumerate(packets) if n == key)
        row["planned_idr"] = key
        row["idr_missing"] = len(packets) - start_seq - sum(seq >= start_seq for seq in retried.received)
    return row


def trial(work, path, case, binaries, frames, packets, index, live, resume_after):
    count = case.affected if case.mode in MODES else 1
    ready, begin = Barrier(count + 1, timeout=9), Future()
    regular = {}
    with server(case, path, binaries) as (addr, _), ThreadPoolExecutor(count) as pool:
        port = int(addr.rsplit(":", 1)[1])
        with closing(Client(port)) as pub:
            start(pub, (work / "input.sdp").read_bytes())
            with background(work, addr, case.mode) as viewers:
                jobs = {}
                for i in range(count):
                    folder = path / f"viewer-{i:02}"
                    folder.mkdir()
                    timed = i % max(1, count // live) == 0
                    jobs[folder] = pool.submit(
                        watch, port, folder, case.mode, packets, ready, begin, timed, resume_after
                    )
                ready.wait()
                host = macos.host()
                if viewers:
                    viewers.stdin.write(b"BEGIN\n")
                    viewers.stdin.flush()
                t0 = clock() + 0.15
                begin.set_result(t0)
                sent, ticks = publish(pub, frames, t0, case.mode)
                if viewers:
                    output, _ = viewers.communicate(timeout=10)
                    if viewers.returncode:
                        raise RuntimeError(f"failed background readers: {viewers.returncode}")
                    regular = json.loads(output)
                busy = macos.busy(host, macos.host())
                results = {p: job.result(timeout=12) for p, job in jobs.items()}
    save(path / "sent.json", [t - t0 for t in sent])
    with ThreadPoolExecutor(5) as pool:
        jobs = [pool.submit(summarize, p, r, index, packets, sent, t0) for p, r in results.items()]
        group = [job.result() for job in jobs]
    lag = max(at - t0 - i / FPS for i, at in enumerate(sent)) * 1000
    info = {
        "server": case.server,
        "mode": case.mode,
        "regular": regular.get("Received", 0),
        "background": regular,
        "host_pct": busy,
        "send_lag_ms": lag,
    }
    info["resume_host_pct"] = ticks
    save(path / "decode.json", info | {"viewers": group})
    print(path.name, info, "fresh", sum(bool(r["fresh"]) for r in group), "/", count, flush=True)
    return info | {"viewers": group}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prepared", type=Path, help="directory with input files from measure.py")
    parser.add_argument("out", type=Path)
    parser.add_argument("--hakudo", type=Path, default=BINARY)
    parser.add_argument("--mediamtx", type=Path, required=True)
    parser.add_argument(
        "--servers", choices=(*SERVERS, *SEND_BUFFERS), nargs="+", default=(*SERVERS, *SEND_BUFFERS)
    )
    parser.add_argument("--modes", choices=(*MODES, "planned"), nargs="+", default=(*MODES, "planned"))
    parser.add_argument("--rounds", type=int, default=ROUNDS)
    parser.add_argument("--resume-after", type=float, choices=(20, 20.5), default=20)
    parser.add_argument("--live", type=int, choices=(1, 2, 5, 10, 25, 50), default=5)
    args = parser.parse_args()
    if args.resume_after != 20 and args.modes != ["stop"]:
        parser.error("delayed resumption requires --modes stop")
    prepared, out = args.prepared.resolve(), args.out.resolve()
    manifest = json.loads((prepared / "metadata.json").read_text())
    binaries = {"hakudo": args.hakudo.resolve(), "mediamtx": args.mediamtx.resolve()}
    if manifest["binary_sha256"] != {k: sha(p) for k, p in binaries.items()}:
        raise ValueError("server binary differs from main comparison")
    if (
        args.rounds < 1
        or len(set(args.servers)) < len(args.servers)
        or len(set(args.modes)) < len(args.modes)
    ):
        parser.error("expected distinct settings and positive repetitions")
    out.mkdir()
    for name in ("input.rtp", "input.sdp"):
        shutil.copy(prepared / name, out)
    report.peak_window(out / "input.rtp", manifest["input"])
    if sha(out / "input.sdp") != manifest["sdp_sha256"]:
        raise ValueError("wrong SDP")
    build_viewers(out)
    frames, packets = stream(out / "input.rtp")
    index = reference(frames, (out / "input.sdp").read_bytes(), out / "reference.log")
    files = [HERE / "recovery.py", HERE / "viewers.go"]
    files.append(HERE.parent / "phase3/wire.py")
    measured = sources()
    if measured != manifest["source_sha256"]:
        raise ValueError("different measurement sources")
    recovery_sources = {f.name: sha(f) for f in files}
    meta = {
        "servers": list(args.servers),
        "modes": list(args.modes),
        "source_sha256": recovery_sources,
        "start": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "input_sha256": manifest["input"]["normalized_sha256"],
        "sdp_sha256": manifest["sdp_sha256"],
        "binary_sha256": {k: sha(p) for k, p in binaries.items()},
        "ffmpeg": run.version("ffmpeg", "-version"),
        "viewers_sha256": sha(out / "viewers"),
        "reference_sha256": hashlib.sha256(b"".join(index)).hexdigest(),
        "retry_seconds": RETRY,
        "resume_after": args.resume_after,
        "attempt_limit": 1,
        "rounds": args.rounds,
        "live": args.live,
        "rows": [],
    }
    cases = [Case(s, 1 if mode == "planned" else 1000, mode) for mode in args.modes for s in args.servers]
    for rep in range(1, args.rounds + 1):
        for case in cases if rep % 2 else reversed(cases):
            data = trial(
                out,
                out / f"{rep:02}-{case.key}",
                case,
                binaries,
                frames,
                packets,
                index,
                args.live,
                args.resume_after,
            )
            meta["rows"].append(dict(rep=rep, **data))
            save(out / "recovery.json", meta)
    if recovery_sources != {f.name: sha(f) for f in files} or sources() != measured:
        raise ValueError("source changed during measurement")
    if meta["binary_sha256"] != {k: sha(p) for k, p in binaries.items()}:
        raise ValueError("trial inputs changed")


if __name__ == "__main__":
    main()
