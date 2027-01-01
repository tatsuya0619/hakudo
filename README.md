# Hakudo

Hakudo is an experimental [RTSP relay](server/) written in [Blood](https://github.com/anomalyco/blood). Each process accepts one live H.264 stream on `/live` and forwards it to multiple viewers over TCP without re-encoding. We measure how memory use and tail latency change as viewers join.

**Use test video on a trusted, single-user machine.** Hakudo listens only on `127.0.0.1` and has no authentication or encryption. Other processes on the same host can publish and watch. Audio, recording, UDP, and LAN streaming are outside the [supported scope](docs/relay.md). Read the [security policy](SECURITY.md) before you start.

Build from source on an Apple Silicon Mac or Ubuntu 24.04 (x86_64 or arm64). The server runs as a single executable, `hakudo`, without a configuration file. Linux also supports a [static build that runs without glibc](docs/development.md#build-a-static-linux-executable). We don't distribute prebuilt binaries yet.

## Try it in one terminal

The [headless playback test](docs/development.md#verify-playback-without-a-display) starts Hakudo, generates test video with FFmpeg, and connects two FFplay viewers. You can run it without a camera, a display, or a video file.

Install [Nix](https://nix.dev/install-nix) with flakes enabled and the [build tools for your platform](docs/development.md#set-up-the-development-environment-with-nix). Use Xcode Command Line Tools on macOS. On Ubuntu, install `build-essential`, `clang`, and `binutils`.

If you don't have a local copy yet, clone the repository.

```sh
git clone https://github.com/tatsuya0619/hakudo.git
cd hakudo
```

From the repository root, open the [development shell](docs/development.md#set-up-the-development-environment-with-nix). It provides [Blood 0.0.26](docs/development.md#install-blood-manually), Go, Python, FFmpeg with `libx264`, and FFplay.

```sh
nix develop --no-update-lock-file
```

In that shell, build the relay and run the test.

```sh
(cd server && BLOOD_THREADS=2 blood --frozen build --release) &&
  python3 -B experiments/phase3/playback.py "$(mktemp -d)/playback" --binary server/hakudo
```

Look for `'frames_each': 180` and a successful exit. Both viewers join an active stream. The test checks their decoded frames against a direct decode and stops the server.

## Watch a test stream

On a machine with a display, open three terminals at the repository root. Run `nix develop --no-update-lock-file` in each one. If you prefer a manual setup, install [Blood 0.0.26 and the platform build tools](docs/development.md#install-blood-manually), FFmpeg with `libx264`, and FFplay. You can then skip the Nix command.

### 1. Start the server

In the first terminal, run the following commands.

```sh
cd server
BLOOD_THREADS=2 blood --frozen build --release && ./hakudo
```

Wait for `event=ready port=8554`. If the port is busy, run `./hakudo --port 0` in `server`. Replace `8554` in both URLs below with the port in the log.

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

Allow a few seconds for the first picture. To add another viewer, run the same command in another terminal with FFplay available. When the publisher finishes, FFplay exits and the server logs `event=idle`. Press Ctrl+C in the first terminal to stop the server.

If you see no video, check the [publishing and playback steps](docs/development.md#publish-and-watch-a-stream) and the [recovery guide](docs/recovery.md). On a Mac, you can also [build, run the standalone executable, and verify playback in one test](docs/release.md#run-the-combined-check).

## What we tested

The [source import checks](docs/release.md#source-import) cover builds and playback on macOS and Linux. The results below predate the [rename to Hakudo](docs/decisions/0011-hakudo.md#historical-test-records).

- In the [Mac mini endurance test](docs/benchmarks/phase-5.md), 1,000 viewers reading at the normal rate on the same host received every RTP packet for 2 hours. By default, Hakudo disconnects slow viewers that reach the send queue limit. Those viewers must reconnect.
- The [short MacBook Air test](docs/benchmarks/phase-5-macbook.md) covered a source build, running the executable on its own, decoding with two FFplay viewers, and streaming to 100 viewers. We ran the [main comparison with MediaMTX](docs/benchmarks/phase-5-comparison.md) on the Mac mini.

## Development and license

Run the following commands from the repository root to build the default executable, run the tests, and check playback as [CI](.github/workflows/ci.yml) does. On Ubuntu, follow up with the [static build and playback checks](docs/development.md#build-a-static-linux-executable).

```sh
nix develop --no-update-lock-file
(ulimit -Sn 2048 && ./scripts/check) &&
  python3 -B experiments/phase3/playback.py "$(mktemp -d)/playback" --binary server/hakudo
```

[Development guide](docs/development.md) · [Contributing](CONTRIBUTING.md) · [Instructions for agents](AGENTS.md)

[Goals](docs/vision.md) · [Status](docs/status.md) · [Roadmap](docs/roadmap.md) · [Research](docs/research/index.md) · [Design decisions](docs/decisions/)

Hakudo uses the [MIT license](LICENSE). See the [third-party software and test data notices](THIRD-PARTY-NOTICES.md) and the [status of source and binary distribution](docs/release.md).
