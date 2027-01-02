"""Capture a short RTP/RTCP stream from FFmpeg and replay it to FFplay under normal conditions."""

import argparse
import os
import re
import socket
import struct
import subprocess
import tempfile
import time
from collections import Counter


def read_request(src, first, url):
    request = (first + src.readline(4096)).decode().strip()
    method, _, version = request.split()
    if version != "RTSP/1.0":
        raise ValueError(version)
    headers = {}
    for _ in range(32):
        line = src.readline(4096)
        if line == b"\r\n":
            break
        name, value = line.decode().split(":", 1)
        headers[name.lower()] = value.strip()
    else:
        raise ValueError("too many headers")
    print(request.replace(url, "/live"), headers.get("transport", ""), headers.get("range", ""))
    length = int(headers.get("content-length", 0))
    if not 0 <= length <= 8192:
        raise ValueError("unexpected body length")
    return method, headers, src.read(length)


def serve(sock, src, url, blocks, sdp, max_blocks, timeout):
    # Expect one track. Stop if the request order or channels differ from the observed exchange.
    publishing = sdp is None
    steps = (
        ["OPTIONS", "ANNOUNCE", "SETUP", "RECORD", "TEARDOWN"]
        if publishing
        else ["OPTIONS", "DESCRIBE", "SETUP", "PLAY"]
    )
    transport = "RTP/AVP/TCP;unicast;interleaved=0-1" + (";mode=record" if publishing else "")
    deadline = time.monotonic() + timeout
    for step in steps:
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError("RTSP exchange")
            first = src.read(1)
            if not first:
                raise EOFError("client closed early")
            if first != b"$":
                break
            header = src.read(3)
            channel, size = struct.unpack("!BH", header)
            if step != "TEARDOWN" or channel > 1 or len(blocks) >= max_blocks:
                raise ValueError("unexpected media direction/channel/count")
            data = src.read(size)
            if len(data) != size or size < (14 if channel == 0 else 4):
                raise ValueError("unexpected packet size")
            blocks.append(first + header + data)

        method, headers, body = read_request(src, first, url)
        if method != step:
            raise ValueError(f"expected {step}, received {method}")
        reply = f"RTSP/1.0 200 OK\r\nCSeq: {headers['cseq']}\r\n"
        if method == "OPTIONS":
            reply += "Public: OPTIONS, ANNOUNCE, DESCRIBE, SETUP, RECORD, PLAY, TEARDOWN\r\n"
        elif method == "ANNOUNCE":
            sdp = body
            print(sdp.decode().strip())
        elif method == "DESCRIBE":
            reply += f"Content-Base: {url}/\r\nContent-Type: application/sdp\r\n"
            reply += f"Content-Length: {len(sdp)}\r\n"
        elif method == "SETUP":
            if headers["transport"] != transport:
                raise ValueError("unexpected transport")
            reply += f"Transport: {transport}\r\nSession: 12345678\r\n"
        else:
            reply += "Session: 12345678\r\n"
        try:
            sock.sendall((reply + "\r\n").encode() + (sdp if method == "DESCRIBE" else b""))
        except (ConnectionResetError, BrokenPipeError):
            if method != "TEARDOWN":  # FFmpeg may close the socket right after TEARDOWN.
                raise
        if method == "PLAY":
            sock.sendall(b"".join(blocks))
    return sdp


def exchange(listener, url, command, blocks, sdp=None, *, max_blocks=512, timeout=8):
    env = dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_RENDER_DRIVER="software", SDL_AUDIODRIVER="dummy")
    # Send stderr to a temporary file so the child cannot block on a full pipe.
    with (
        tempfile.TemporaryFile() as output,
        subprocess.Popen(command + [url], stdin=subprocess.DEVNULL, stderr=output, env=env) as client,
    ):
        try:
            sock, _ = listener.accept()
            with sock, sock.makefile("rb") as src:
                sock.settimeout(5)
                sdp = serve(sock, src, url, blocks, sdp, max_blocks, timeout)
            client.wait(timeout=8)
            output.seek(0)
            log = output.read()
            if client.returncode:
                raise RuntimeError(log.decode(errors="replace"))
            return sdp, log
        finally:
            if client.poll() is None:
                client.kill()
                client.wait()


def inspect_packets(blocks, limit, expect_bye):
    rtcp_types = set()
    nal_types = Counter()
    idr = []
    for index, block in enumerate(blocks):
        if block[1] == 1:
            types = []
            offset = 4
            while offset < len(block):
                _, packet_type, length = struct.unpack_from("!BBH", block, offset)
                types.append(packet_type)
                offset += (length + 1) * 4
            if offset != len(block):
                raise ValueError("unexpected RTCP length")
            rtcp_types.update(types)
            print("RTCP", types)
            continue
        # This input has a 4-byte $ header, a fixed 12-byte RTP header, and one slice per IDR frame.
        if block[4] != 0x80:
            raise ValueError("expected fixed RTP header")
        nal = block[16] & 31
        nal_types[nal] += 1
        if nal == 5 or (nal == 28 and block[17] & 0x80 and block[17] & 31 == 5):
            idr.append(index)
    if 200 not in rtcp_types or (203 in rtcp_types) != expect_bye:
        raise ValueError(f"unexpected RTCP types: {rtcp_types}")
    largest = max(len(b) - 4 for b in blocks if b[1] == 0)
    if limit and largest > limit:
        raise ValueError(f"RTP length {largest} exceeds {limit}")
    print("RTP max bytes", largest)
    print("RTP NAL types", dict(nal_types), "IDR starts", len(idr))
    return idr, largest


def showinfo_checksums(log):
    # Split on frame numbers because other threads can log messages within a record.
    records = re.split(rb"\bn:\s*(\d+)\s+pts:", log)
    frames = []
    if re.search(rb"\bchecksum:", records[0]):
        raise ValueError("checksum without a frame number")
    for number, body in zip(records[1::2], records[2::2], strict=True):
        checksums = re.findall(rb"\bchecksum:([A-Fa-f0-9]{8})\b", body)
        if int(number) != len(frames) or len(checksums) != 1:
            raise ValueError(f"unexpected showinfo record at frame {len(frames)}")
        frames.append(checksums[0])
    return frames


def decode(listener, url, blocks, sdp, expected_frames):
    _, log = exchange(
        listener,
        url,
        [
            "ffplay",
            "-hide_banner",
            "-nostats",
            "-autoexit",
            "-an",
            "-noframedrop",
            "-vf",
            "showinfo",
            "-rtsp_transport",
            "tcp",
        ],
        blocks,
        sdp,
    )
    frames = showinfo_checksums(log)
    print("decoded frames", len(frames))
    if len(frames) != expected_frames:
        raise RuntimeError(log.decode(errors="replace"))
    return frames


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bye", action="store_true", help="pass send_bye to FFmpeg")
    parser.add_argument("--late", action="store_true", help="replay from the second IDR frame")
    parser.add_argument(
        "--pkt-size", type=int, choices=[1200, 1452], help="maximum FFmpeg RTP packet size in bytes"
    )
    parser.add_argument(
        "--mediamtx", action="store_true", help="relay to two viewers via MediaMTX at 127.0.0.1:18554"
    )
    args = parser.parse_args()
    if args.mediamtx and (args.bye or args.late):
        parser.error("--mediamtx cannot be combined with --bye or --late")
    blocks = []
    with socket.socket() as listener:
        listener.settimeout(5)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        url = f"rtsp://127.0.0.1:{listener.getsockname()[1]}/live"
        sdp, _ = exchange(
            listener,
            url,
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x90:rate=10",
                "-frames:v",
                "16",
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "1",
                "-g",
                "8",
                "-bf",
                "0",
                "-sc_threshold",
                "0",
                "-f",
                "rtsp",
                "-rtsp_transport",
                "tcp",
                *(["-pkt_size", str(args.pkt_size)] if args.pkt_size else []),
                *(["-rtpflags", "send_bye"] if args.bye else []),
            ],
            blocks,
        )
        idr, largest = inspect_packets(blocks, args.pkt_size, args.bye)
        if len(idr) != 2:
            raise ValueError("expected two IDR starts")
        if args.mediamtx:
            from mediamtx_probe import compare

            if largest != (args.pkt_size or 1472):
                raise ValueError("input did not reach the expected packet size")
            reference = decode(listener, url, blocks, sdp, 16)
            relayed_sdp, relayed = compare(sdp, blocks)
            if decode(listener, url, relayed, relayed_sdp, 16) != reference:
                raise ValueError("decoded frame checksums differ")
            print("matching frame checksums")
        elif args.late:
            decode(listener, url, blocks[idr[1] :], sdp, 8)
        else:
            decode(listener, url, blocks, sdp, 16)


if __name__ == "__main__":
    main()
