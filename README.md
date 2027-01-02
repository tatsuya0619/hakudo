# Hakudo

Hakudo is an experimental [RTSP relay](server/) written in [Blood](https://github.com/anomalyco/blood). One process relays multiple live H.264 streams over TCP without re-encoding. Use a different path for each publisher. Viewers choose a stream by opening its URL.

**Start with synthetic video on a single-user machine.** By default, Hakudo accepts unencrypted RTSP only on `127.0.0.1`. Any local process can publish or watch. For a controlled private LAN, [enable RTSPS with client certificates](docs/protected-access.md) and give each client permission to publish or watch specific paths. Read the [security policy](SECURITY.md) first. Audio, recording and UDP remain outside the [supported scope](docs/relay.md).

Build from source on an Apple Silicon Mac or Ubuntu 24.04 (x86_64 or arm64). Each platform has one executable, `hakudo`, for both modes. It includes OpenSSL. The [Linux executable](docs/development.md#build-a-static-linux-executable) also includes musl and runs without glibc. We don't distribute prebuilt binaries yet.

## Try it in one terminal

The [headless playback test](docs/development.md#verify-playback-without-a-display) starts Hakudo, generates test video with FFmpeg, and connects two FFplay viewers. You can run it without a camera, a display, or a video file.

Install [Nix](https://nix.dev/install-nix) with flakes enabled and the [build tools for your platform](docs/development.md#set-up-the-development-environment-with-nix). Use Xcode Command Line Tools on macOS 15 or later with Apple Silicon. On Ubuntu, install `build-essential`, `clang`, and `binutils`.

If you don't have a local copy yet, clone the repository.

```sh
git clone https://github.com/tatsuya0619/hakudo.git
cd hakudo
```

From the repository root, open the [development shell](docs/development.md#set-up-the-development-environment-with-nix). It provides [Blood 0.0.30](docs/development.md#install-blood-manually), Go, Python, OpenSSL, FFmpeg with `libx264`, and FFplay.

```sh
nix develop --no-update-lock-file
```

In that shell, build the relay and run the test.

```sh
./scripts/build &&
  python3 -B experiments/phase3/playback.py "$(mktemp -d)/playback" --binary server/hakudo
```

Look for `'frames_each': 180` and a successful exit. Both viewers join an active stream. The test checks their decoded frames against a direct decode and stops the server.

To try two publishers on the same port without a display, run this after the build.

```sh
python3 -B experiments/phase3/multistream.py "$(mktemp -d)/multiple"
```

Look for 180 decoded frames on each of `/live` and `/floor/camera-2`. The test checks that each viewer received the correct video.

To test authenticated publishing and playback locally with temporary certificates, run the following command. It compares 180 decoded frames against a direct decode.

```sh
python3 -B experiments/phase8/playback.py "$(mktemp -d)/protected"
```

The [protected access guide](docs/protected-access.md) covers creating identities, connecting from separate machines, checking permissions and spotting a stalled stream with `--health-ms 1000`.

## Watch a test stream

On a machine with a display, open three terminals at the repository root. Run `nix develop --no-update-lock-file` in each one.

### 1. Start the server

In the first terminal, run the following commands.

```sh
./scripts/build && ./server/hakudo
```

Wait for `event=ready port=8554`. If the port is busy, run `./server/hakudo --port 0` from the repository root. Replace `8554` in all URLs below with the port in the log.

### 2. Publish with FFmpeg

In the second terminal, send 75 seconds of test video to `/live`.

```sh
ffmpeg -hide_banner -re -f lavfi -i testsrc2=size=1280x720:rate=30 \
  -frames:v 2250 -an -c:v libx264 -threads 1 -preset veryfast \
  -b:v 2M -maxrate 2M -bufsize 2M -g 60 -sc_threshold 0 \
  -x264-params slices=1:open-gop=0 \
  -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:8554/live
```

Keep `-an` for video-only publishing. Hakudo rejects an audio track with RTSP 415. At 30 fps, `-g 60` gives new viewers a keyframe about every 2 seconds. This example uses the [tested FFmpeg defaults](docs/benchmarks/phase-6.md) for B-frames and packet size.

### 3. Watch with FFplay

Once FFmpeg's `frame` counter starts moving, run this command in the third terminal.

```sh
ffplay -autoexit -an -rtsp_transport tcp rtsp://127.0.0.1:8554/live
```

Allow a few seconds for the first picture. To add another viewer, run the same command in another terminal. FFplay exits when its publisher finishes.

### Add a second stream

Keep Hakudo running. In another terminal with FFmpeg, publish a smaller, mirrored test pattern on the same port.

```sh
ffmpeg -hide_banner -re -f lavfi -i testsrc2=size=640x360:rate=30 -vf hflip \
  -frames:v 2250 -an -c:v libx264 -threads 1 -preset veryfast \
  -b:v 1M -maxrate 1M -bufsize 1M -g 60 -sc_threshold 0 \
  -x264-params slices=1:open-gop=0 \
  -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:8554/floor/camera-2
```

Open the second URL in another terminal with FFplay.

```sh
ffplay -autoexit -an -rtsp_transport tcp rtsp://127.0.0.1:8554/floor/camera-2
```

Each [path](docs/relay.md#stream-names) accepts one publisher. Stop one FFmpeg process to see the other stream continue. After all clients leave, look for `event=idle`. Press Ctrl+C in the server terminal to stop Hakudo.

If you see no video, check the [publishing and playback steps](docs/development.md#publish-and-watch-a-stream) and the [recovery guide](docs/recovery.md). On a Mac, you can also [build, run the standalone executable, and verify playback in one test](docs/release.md#run-the-combined-check).

## What we tested

- The [protected access checks](docs/benchmarks/phase-8.md) cover client identity, per-path permissions, frame progress and the cost of TLS on loopback.
- We [checked simultaneous playback](docs/benchmarks/phase-7.md) and measured the cost of serving 1,000 local viewers on one path or 100 paths. The load test uses [higher connection and process limits](docs/development.md#set-connection-and-memory-limits).
- The [H.264 compatibility checks](docs/benchmarks/phase-6.md) cover B-frames, default FFmpeg packet sizes and dynamic RTP payload types.

The following tests predate the [rename to Hakudo](docs/decisions/0011-hakudo.md#historical-test-records).

- In the [Mac mini endurance test](docs/benchmarks/phase-5.md), 1,000 viewers reading at the normal rate on the same host received every RTP packet for 2 hours. By default, Hakudo disconnects slow viewers that reach the send queue limit. Those viewers must reconnect.
- The [short MacBook Air test](docs/benchmarks/phase-5-macbook.md) covered a source build, running the executable on its own, decoding with two FFplay viewers, and streaming to 100 viewers. We ran the [main comparison with MediaMTX](docs/benchmarks/phase-5-comparison.md) on the Mac mini.

## Development and license

Run the following commands from the repository root to build the relay, run the tests and check playback as [CI](.github/workflows/ci.yml) does.

```sh
nix develop --no-update-lock-file
work=$(mktemp -d)
(ulimit -Sn 2048 && ./scripts/check) &&
  python3 -B experiments/phase3/playback.py "$work/playback" &&
  python3 -B experiments/phase3/playback.py "$work/defaults" --ffmpeg-defaults &&
  python3 -B experiments/phase3/multistream.py "$work/multiple" \
    --references "$work/playback/result.json" "$work/defaults/result.json" &&
  python3 -B experiments/phase8/playback.py "$work/protected" --reference "$work/defaults/result.json"
```

[Development guide](docs/development.md) · [Contributing](CONTRIBUTING.md) · [Instructions for agents](AGENTS.md)

[Goals](docs/vision.md) · [Status](docs/status.md) · [Roadmap](docs/roadmap.md) · [Research](docs/research/index.md) · [Design decisions](docs/decisions/)

Hakudo uses the [MIT license](LICENSE). See the [third-party software and test data notices](THIRD-PARTY-NOTICES.md) and the [status of source and binary distribution](docs/release.md).
