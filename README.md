# Hakudo

Hakudo is an experimental [RTSP relay](server/) written in [Blood](https://github.com/anomalyco/blood). One process relays multiple live [H.264 or H.265 streams](docs/relay.md#video-formats) with optional [AAC audio](#publish-with-aac-audio) over TCP without re-encoding. Give each publisher or [upstream RTSP source](#pull-an-rtsp-stream) its own path. Viewers choose a stream by opening its local URL.

**Start with synthetic video on a single-user machine.** By default, Hakudo accepts unencrypted RTSP only on `127.0.0.1`. Any local process can publish or watch. For a controlled private LAN, [enable RTSPS with client certificates](docs/protected-access.md) and give each client permission to publish or watch specific paths. Read the [security policy](SECURITY.md) first. Recording and UDP remain outside the [supported scope](docs/relay.md).

Build from source on an Apple Silicon Mac or Ubuntu 24.04 (x86_64 or arm64). Each platform has one executable, `hakudo`, for both modes. It includes OpenSSL. The [Linux executable](docs/development.md#build-a-static-linux-executable) also includes musl and runs without glibc. We don't distribute prebuilt binaries yet.

## Try it in one terminal

The [headless playback test](docs/development.md#verify-playback-without-a-display) starts Hakudo, generates test video with FFmpeg, and connects two FFplay viewers. You can run it without a camera, a display, or a video file.

Install [Nix](https://nix.dev/install-nix) with flakes enabled and the [build tools for your platform](docs/development.md#set-up-the-development-environment-with-nix). Use Xcode Command Line Tools on macOS 15 or later with Apple Silicon. On Ubuntu, install `build-essential`, `clang`, and `binutils`.

If you don't have a local copy yet, clone the repository.

```sh
git clone https://github.com/tatsuya0619/hakudo.git
cd hakudo
```

From the repository root, open the [development shell](docs/development.md#set-up-the-development-environment-with-nix). It provides [Blood 0.0.30](docs/development.md#install-blood-manually), Go, Python, OpenSSL, FFmpeg with `libx264` and `libx265`, and FFplay.

```sh
nix develop --no-update-lock-file
```

In that shell, build the relay and run the test.

```sh
./scripts/build &&
  python3 -B experiments/phase3/playback.py "$(mktemp -d)/playback" --binary server/hakudo
```

Look for `'frames_each': 180` and a successful exit. Both viewers join an active stream. The test checks their decoded frames against a direct decode and stops the server.

To test sound and video together without a display or speakers, run the [audio playback check](docs/development.md#verify-playback-without-a-display).

```sh
python3 -B experiments/phase9/playback.py "$(mktemp -d)/audio"
```

Look for `'video_frames': 420` and `'pairs': 13`. FFplay decodes both tracks. The test compares the timestamps of a white flash and a tone every second. To check decoding without virtual output devices, add `--viewer ffmpeg`. This is the [macOS CI setup](docs/benchmarks/phase-9.md#ci-viewers).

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

Use `-an` for video only. To send sound, use the [AAC example](#publish-with-aac-audio). At 30 fps, `-g 60` gives new viewers a keyframe about every 2 seconds. This example uses the [tested FFmpeg defaults](docs/benchmarks/phase-6.md) for B-frames and packet size.

### 3. Watch with FFplay

Once FFmpeg's `frame` counter starts moving, run this command in the third terminal.

```sh
ffplay -autoexit -an -rtsp_transport tcp rtsp://127.0.0.1:8554/live
```

Allow a few seconds for the first picture. To add another viewer, run the same command in another terminal. FFplay exits when its publisher finishes.

### Publish with AAC audio

With Hakudo still running, use a new path, `/sync`. In the publisher terminal, generate 75 seconds of H.264 with a stereo test tone.

```sh
ffmpeg -hide_banner -re -f lavfi \
  -i 'avsynctest=s=640x360:fr=30:sr=48000:p=1:d=75[out1][out0]' \
  -map 0:v -map 0:a -pix_fmt yuv420p -c:v libx264 -threads:v 1 \
  -preset veryfast -g 60 -sc_threshold 0 -c:a aac -ar 48000 -ac 2 \
  -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:8554/sync
```

Start FFplay at low volume in the viewer terminal. You should hear one beep per second as the center of the picture flashes.

```sh
ffplay -autoexit -volume 10 -rtsp_transport tcp rtsp://127.0.0.1:8554/sync
```

If sound and picture start out of sync, try adding `-muxdelay 0` before `-f rtsp` in the publisher command. This reduced the initial clock difference in our [test with quiet intervals](docs/benchmarks/phase-9.md#startup-and-audio-packet-count) but sent many more audio packets.

To inspect the tracks while publishing, use FFprobe. Look for H.264 at 640×360 and AAC-LC with two channels at 48,000 Hz.

```sh
ffprobe -hide_banner -v error -rtsp_transport tcp \
  -show_entries stream=index,codec_name,sample_rate,channels,profile,width,height \
  -of json rtsp://127.0.0.1:8554/sync
```

Each publisher sends one video track, either H.264 or H.265 (HEVC). It can add one [AAC-LC track](docs/relay.md#aac-audio) at 44.1 or 48 kHz, mono or stereo. An unsupported track rejects the entire publication with RTSP 415. Viewers can select just one track with `-allowed_media_types video` or `-allowed_media_types audio` before the URL.

### Add a second stream

Keep Hakudo running. Run this H.265 publisher alongside the H.264 example. It sends a smaller, mirrored test pattern on a second path using the same port.

```sh
ffmpeg -hide_banner -re -f lavfi -i testsrc2=size=640x360:rate=30 -vf hflip \
  -frames:v 2250 -an -c:v libx265 -threads 1 -preset veryfast -pix_fmt yuv420p -g 60 \
  -x265-params pools=none:frame-threads=1:scenecut=0:open-gop=0 \
  -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:8554/floor/camera-2
```

Open the second URL in another terminal with FFplay. The viewer needs an HEVC decoder. Hakudo forwards the encoded video, so an H.264-only player cannot watch this path.

```sh
ffplay -autoexit -an -rtsp_transport tcp rtsp://127.0.0.1:8554/floor/camera-2
```

Each [path](docs/relay.md#stream-names) accepts one publisher. Stop one FFmpeg process to see the other stream continue. After all clients leave, look for `event=idle`. Press Ctrl+C in the server terminal to stop Hakudo.

If you see no video, check the [publishing and playback steps](docs/development.md#publish-and-watch-a-stream) and the [recovery guide](docs/recovery.md). On a Mac, you can also [build, run the standalone executable, and verify playback in one test](docs/release.md#run-the-combined-check).

## Pull an RTSP stream

If a camera or server already serves [H.264 or H.265](docs/relay.md#video-formats), Hakudo can connect to it and share one upstream connection among viewers. Use a trusted source on loopback or an isolated private network. The upstream connection is **unencrypted and unauthenticated**, even when viewers use RTSPS.

For a source running on port 9554, map its `/source` stream to the local path `/front`.

```sh
work=$(mktemp -d)
printf '%s\n' '/front rtsp://127.0.0.1:9554/source' > "$work/pulls.txt"
./server/hakudo --pulls "$work/pulls.txt"
```

After `event=pull_live`, open `rtsp://127.0.0.1:8554/front` with FFplay over TCP. Hakudo retries when the source goes offline. Reopen the viewer after the source returns. The [pull guide](docs/rtsp-pull.md) shows how to try this with FFmpeg, configure multiple sources and diagnose a failed connection.

Hakudo uses sender reports to synchronize audio and video by default. If the source replaces the original timestamps, try `clock=arrival` at the end of that source's row and restart Hakudo. [Compare playback](docs/rtsp-pull.md#check-audio-synchronization) before keeping the estimate.

## What we tested

- The [H.265 checks](docs/benchmarks/phase-10-h265.md) cover joining an open GOP, recovering after packet loss and decoding HEVC with AAC through two relays.
- The [RTSP pull checks](docs/benchmarks/phase-10-pull.md) cover Hakudo and MediaMTX as sources, protected viewing and recovery after source loss.
- The [audio checks](docs/benchmarks/phase-9.md) cover H.264 with AAC, late joins, loss, reconnection, and audio and video synchronization.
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
  python3 -B experiments/phase8/playback.py "$work/protected" --reference "$work/defaults/result.json" &&
  python3 -B experiments/phase10/playback.py "$work/pull" --tls &&
  python3 -B experiments/phase10/open_gop.py "$work/open-gop" &&
  python3 -B experiments/phase10/playback.py "$work/hevc" --tls --codec h265
```

[Development guide](docs/development.md) · [Contributing](CONTRIBUTING.md) · [Instructions for agents](AGENTS.md)

[Goals](docs/vision.md) · [Status](docs/status.md) · [Roadmap](docs/roadmap.md) · [Research](docs/research/index.md) · [Design decisions](docs/decisions/)

Hakudo uses the [MIT license](LICENSE). See the [third-party software and test data notices](THIRD-PARTY-NOTICES.md) and the [status of source and binary distribution](docs/release.md).
