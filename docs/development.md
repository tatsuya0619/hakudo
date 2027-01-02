# Development guide

Test the [server](../server/) on a trusted machine that only you use. The default listener binds to `127.0.0.1`. Other processes on the machine can publish and watch without authentication. See [protected access](protected-access.md) to use TLS on loopback or a controlled LAN.

[Scope and limits](relay.md) · [Recovery](recovery.md) · [Distribution and reproducibility](release.md) · [Project status](status.md) · [Roadmap](roadmap.md)

## Tools and test environments

| Task | Tools or platforms | Details |
| --- | --- | --- |
| Implementation and tests | Blood and its built-in test runner | Pinned to 0.0.30. [Set up and check the version](#install-blood-manually). |
| Builds and functional tests | Apple Silicon Mac, Ubuntu 24.04 on x86_64 and arm64 | Use the [Nix development shell](#set-up-the-development-environment-with-nix). |
| Publishing and playback | FFmpeg as publisher, FFplay or FFmpeg as viewer | Use FFmpeg and FFplay 9.0.2 with `libx264` and `libx265` to test H.264 and H.265 with optional AAC. Hakudo itself uses neither codec library. |
| Performance comparison | MediaMTX | We [measured the baseline](benchmarks/phase-2.md) with v1.23.0. |
| Load generation and measurements | Go 1.27.4 and Python 3.10 or later | Standard libraries only. Process measurements require macOS. |

The [short Mac test](release.md#run-the-combined-check) requires Python 3.10 or later for `zip(strict=True)` and `itertools.pairwise`. The [full suite](#required-pr-and-ci-checks) also uses `unittest.TestCase.enterContext` and requires 3.11 or later. Check `python3 --version` before testing. The Hakudo server itself uses neither Python nor Go.

### Set up the development environment with Nix

Install [Nix](https://nix.dev/install-nix) and the build tools for your operating system.

- **macOS 15 or later on Apple Silicon** · Install Xcode Command Line Tools. Run `xcrun clang --version`. Blood requires Apple Clang 17+ or upstream Clang 18+.
- **Ubuntu 24.04** · Install `build-essential`, `clang`, and `binutils`. The shell uses `/usr/bin/clang`. Nix supplies LLD and musl for the [static executable](#build-a-static-linux-executable). Native compiler tests still use the host ABI. For [Blood 0.0.30](https://github.com/anomalyco/blood/blob/v0.0.30/README.md#L54-L63) on x86_64, use Clang 16 or later and a Haswell or Zen CPU or newer. On arm64, use Clang 18 or later and a CPU equivalent to Graviton2 or Raspberry Pi 5 or newer.

Run this command from the repository root.

```sh
nix develop --no-update-lock-file
```

The [development shell](https://nix.dev/manual/nix/stable/command-ref/new-cli/nix3-develop) uses the versions in [flake.nix](../flake.nix) and [flake.lock](../flake.lock). It provides Blood 0.0.30, Go 1.27.4, Python 3.14.10, OpenSSL 3.5.9 and FFmpeg 9.0.2, including FFplay and FFprobe. Build with `./scripts/build` and launch `./server/hakudo` from the repository root. Run `exit` to return to your original shell. Only comparisons need [a separate MediaMTX installation](release.md#compare-with-mediamtx).

- If `nix-command` or `flakes` is disabled, use `nix --extra-experimental-features 'nix-command flakes' develop --no-update-lock-file` instead.
- For automatic environment switching, enable the shell hook for [direnv](https://direnv.net/man/direnv.1.html) 2.38.0 or later. Review [.envrc](../.envrc) and run `direnv allow`. If [prompted to approve](https://direnv.net/man/direnv-stdlib.1.html) `flake.nix` and `flake.lock`, review both and run `direnv allow` again. Review the files again whenever they change.
- Use `nix flake update blood` or `nix flake update nixpkgs` only when [updating versions](https://nix.dev/manual/nix/stable/command-ref/new-cli/nix3-flake-update). Review the lock file diff and reopen the development shell.

#### Update the Blood toolchain

1. Run `nix flake update blood`. Check which version the new input provides. Update the Linux arm64 SHA-256 in `flake.nix` from the same [official release](https://github.com/anomalyco/blood/releases). Leave `nixpkgs` unchanged.
2. In the new shell, run `BLOOD_TOOLCHAIN=local blood rewrite --to X.Y.Z` in both [server](../server/) and [experiments/phase1](../experiments/phase1/). Substitute the new version. This previews the migration using the new compiler while each package still pins the old one. Review the output. To apply it, run the same command with `--apply` in a separate clean checkout of the original revision for each package. Keep the new shell active. Copy the changes back to your upgrade branch.
3. Check both `toolchain` fields, run the [required checks](#required-pr-and-ci-checks), and verify playback. Update the manual download hashes and review the [distribution notices](../THIRD-PARTY-NOTICES.md). Check memory reservations and compare load results when the runtime changes. See the [0.0.30 upgrade](benchmarks/blood-0-0-30.md).

`blood guide upgrading` explains the [migration commands](https://github.com/anomalyco/blood/blob/v0.0.30/README.md#L63). Use `blood update --check` to check for a compiler release. `blood update` updates a personal installation. It leaves the Nix lock file and both project pins unchanged.

### Install Blood manually

Installing Blood alone works for the Phase 1 prototype. The relay also needs headers and static archives. Use the development shell for the supported build. The following example downloads the [official Blood 0.0.30 distribution](https://github.com/anomalyco/blood/releases/tag/v0.0.30) with `curl`, verifies its SHA-256 with `shasum`, and extracts it into a temporary directory.

```sh
blood_dir=$(mktemp -d "${TMPDIR:-/tmp}/hakudo-blood.XXXXXXXX") && (
  case "$(uname -s)-$(uname -m)" in
    Darwin-arm64) platform=macos-arm64; hash=302e8fa1c7cdf15822870f8c4577eb7fd1f4796f06beedba6f545f2ac55007ed ;;
    Linux-x86_64) platform=linux-x86_64; hash=634709a5df3dcea0b6922ad6d48c426cfe92987f1457c4a13e678ab4915cf1ab ;;
    Linux-aarch64) platform=linux-arm64; hash=db755c912a1de54152ba1cb7bebcc0cf7266356416df4f29e650df3bae96a387 ;;
    *) echo "Unsupported OS or CPU" >&2; exit 1 ;;
  esac
  cd "$blood_dir" &&
  curl -fsSL "https://github.com/anomalyco/blood/releases/download/v0.0.30/blood-0.0.30-$platform.tar.gz" -o blood.tar.gz &&
  echo "$hash  blood.tar.gz" | shasum -a 256 -c - &&
  tar -xzf blood.tar.gz &&
  ./blood --version
) && export PATH="$blood_dir:$PATH"
```

Check for `blood 0.0.30`. The `PATH` change applies only to this shell. If you install `blood` elsewhere, keep `std-store/` and `share/` from the same distribution alongside it.

The [build script](../scripts/build) stages a fresh package under `dist/` and uses `blood --frozen`. Blood needs regular files for the [native interface](../server/tls.c). The script copies the headers under `include/openssl` and the static `libssl.a` and `libcrypto.a` archives under `lib` inside the temporary package. Direct Blood calls in `server/` lack those files.

If you manage the toolchain yourself, match [the shell](../flake.nix). Set `HAKUDO_OPENSSL_DEV` and `HAKUDO_OPENSSL` to the native header and library prefixes. The former contains `include/openssl`, the latter `lib`. Linux also needs the corresponding musl prefixes `HAKUDO_MUSL_OPENSSL_DEV` and `HAKUDO_MUSL_OPENSSL`, `HAKUDO_MUSL_DEV/include`, `BLOOD_MUSL_SYSROOT/lib`, LLD and Clang. Keep ABI, CPU and versions consistent. The tests need the OpenSSL CLI. None of these paths or tools is required at runtime.

## Publish and watch a stream

When switching from an older version, run `./scripts/build && ./server/hakudo` from the repository root. An older executable may still be present after the build. Pass the server path with `--hakudo` to the Phase 4 scripts `measure.py`, `pacing.py`, and `recovery.py`. Use `--binary` with the Phase 3 script `load.py`. See the [rename and historical test records](decisions/0011-hakudo.md).

Follow the [test stream instructions](../README.md#watch-a-test-stream) to start the server, publish, and watch. If streaming fails, check the following.

- Check both video encoders with `ffmpeg -hide_banner -encoders | grep -E ' libx26[45] '`. See the [H.265 example](../README.md#add-a-second-stream) for a second path. FFmpeg 9.0.2 can use its default B-frame and packet size settings. Keep `-an` for video only, or [include AAC audio](../README.md#publish-with-aac-audio). Use frequent keyframes. The sample's 2-second interval fits the default 3-second wait for an IDR or H.265 CRA.
- Use `rtsp://127.0.0.1:8554/live` for both the publisher and the viewer. Use IPv4 loopback. To [publish another stream](../README.md#add-a-second-stream), change the path in both URLs. Names are case-sensitive. Viewing before the publisher starts returns `404`. Joining midstream can take about 2 seconds while waiting for the next IDR frame, plus FFplay startup and decoder setup.
- For RTSP 415, check the [input diagnostics](relay.md#input-diagnostics) in the server log. If the relay reports `rtp_too_large`, check the sender's packet size and the relay's `--rtp-bytes` setting.
- Run `./server/hakudo --help` to see limits and units. After Ctrl+C, `event=stopped` should report 0 for `active`, `refs`, `bodies`, `queued`, `bytes`, and `stream`.

By default, Hakudo disconnects a slow viewer if the send queue cannot stay within its limits. For plaintext RTSP on macOS, `./server/hakudo --resync 1` lets you try [dropping unsent video and waiting for the next keyframe on the same connection](relay.md#experimental-recovery-for-slow-viewers). Depending on when reads resume, [video may fail to return even while the connection stays open](benchmarks/phase-4.md#delaying-read-resumption-by-05-seconds). Use this option for comparison experiments.

To [monitor frame progress](relay.md#monitor-frame-progress), add `--health-ms 1000` when starting the relay. Watch the `event=health` lines in its terminal. Stop sending video without closing the publisher connection to see the state change to `stalled`. Stopping FFmpeg with Ctrl+C closes the connection and ends the stream instead.

## Set connection and memory limits

Pass limits when starting `./server/hakudo` from the repository root. The defaults set ceilings of 1,024 connections, 32 MiB per path, and 64 MiB in total. The connection count includes every publisher, viewer and connection in setup. To change only the connection count, specify a positive integer, for example `./server/hakudo --max-connections 2048`. Passing `0` prevents startup.

For protected access, add [all five TLS and grant options](protected-access.md#start-the-relay). The [additional TLS reservations](relay.md#how-the-reservations-work) can limit admission well before the socket cap. The [1,000-viewer comparison](benchmarks/phase-8.md) uses 256 MiB for both modes. Leave headroom for simultaneous handshakes and input growth.

This plaintext example sets 10,000 connections, 128 MiB per path, and 256 MiB in total. On the tested Mac, send slots alone require 61,440,000 B for 10,000 connections (48 B × 128 slots × 10,000 connections). Putting all these clients on one path would exceed the default 32 MiB path budget. We have not measured streaming performance with 10,000 viewers.

```sh
ulimit -n
./server/hakudo --max-connections 10000 --stream-bytes 134217728 --process-bytes 268435456
```

- Check `max` in `event=ready` for the admission limit. Hakudo leaves 16 file descriptors (FDs) free. With `ulimit -n` at 4,096, the log shows `max=4080`. To use all 10,000 connections, set the soft FD limit to at least 10,016.
- Specify memory in bytes. The `--process-bytes` limit covers all paths together. The `--stream-bytes` limit applies separately to each path. Both accept 1 B to 1 GiB. Keep the stream budget at or below the process budget. In `ready`, `stream_limit` and `process_limit` are budgets. The `stream` and `bytes` fields show the startup reservations.
- If fixed reservations fail, the server exits with code 2 before listening. If connection slots are the cause, reduce `--max-connections` or increase `--process-bytes`.
- After startup, check `reason` in `event=refused` for rejected connections. The `connection_limit` reason means the server reached its connection cap. The `memory_limit` reason means the process could not reserve the connection. Later, `ANNOUNCE` or `DESCRIBE` can return `503`. Check `event=closed` for `stream_limit` on the chosen path or `process_limit` across paths.

For the [100-stream comparison](benchmarks/phase-7.md), we used the following settings for both workloads. The 100 publishers and 1,000 viewers together require 1,100 connections. The process reserves space for each source and one frame per path, so the default 64 MiB is too small for this test.

```sh
(ulimit -Sn 2048 && ./server/hakudo --max-connections 1100 --process-bytes 134217728)
```

[Reservations and RSS](relay.md#connection-lifetime-and-budgets) · [Why the limits are independent](decisions/0009-connection-limits.md)

## Required PR and CI checks

[GitHub Actions](../.github/workflows/ci.yml) runs on PRs targeting `main` and pushes to `main`. Three [runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) run in parallel on macOS 26 arm64 and Ubuntu 24.04 x86_64 and arm64. Each builds one release executable and uses it for both the local and protected [playback checks](#verify-playback-without-a-display). CI uploads no binaries or test media.

To use the same tools locally, run this command from the repository root.

```sh
nix develop --no-update-lock-file -c ./scripts/check
```

Inside the development shell, run `./scripts/check` directly. For a manual setup, see the [build inputs](#install-blood-manually). Also provide Go with cgo enabled and Python 3.11 or later.

The [check script](../scripts/check) covers the following.

- Blood type and ownership checks, lint, native tests, the release build, and dynamic dependencies
- Go vet and race detection, Python tests, and recomputation of 3 sets of Phase 2 CSV files
- [Playback, reconnection, and delivery records from Phase 3 and after optimization](../experiments/phase3/test_evidence.py), plus [integration tests over real TCP connections](../experiments/phase3/test_relay.py)
- [Phase 4 comparison conditions and saved results](../experiments/phase4/) and [Phase 5 recovery tests and records](../experiments/phase5/)
- [Phase 7](../experiments/phase7/) checks for packet routing, delivery and the saved measurement series
- [Phase 8](../experiments/phase8/) checks for mutual TLS, grant enforcement, stream health, timeouts and cleanup
- [Phase 9](../experiments/phase9/) checks for track selection, AAC boundaries, packet loss, clock reports and synchronization, including [recomputing the recorded offsets](../experiments/phase9/test_sync_evidence.py)
- [Phase 10](../experiments/phase10/) checks for outbound RTSP, session timing, path reservations, authorized viewing, reconnects, H.265 packets and mixed-codec paths

If FFmpeg is present, the script also checks decoding of a small IDR frame. Running `scripts/check` alone requires neither FFplay nor MediaMTX. Run endurance tests separately.

On macOS, `otool` verifies standard library paths. On Linux, `readelf` verifies that the executable is static. Linux tests count open FDs via `/proc/<pid>/fd`. Only macOS runs the 2 process measurement tests and 5 tests of `--resync 1`, including an audio-only reader resuming on a complete AAC unit. Linux checks that the server rejects `--resync 1` at startup.

The [audio tests](../experiments/phase9/test_audio.py) include 1,000 simultaneous subscriptions distributed across both tracks, audio alone and video alone. This test needs a soft FD limit of at least 1,065. The `test_more_than_1024_viewers` test connects 1 publisher and 1,025 viewers at once. It skips when the soft FD limit is below 1,090, leaving the load generator 64 extra descriptors. CI checks that FFmpeg starts and sets the soft FD limit to 2,048 so decoding and both large connection tests run. If your soft limit is low and the hard limit allows it, run `(ulimit -Sn 2048 && ./scripts/check)` inside the development shell.

To check the server on its own, run the following.

```sh
(
  set -e
  export BLOOD_THREADS=2 BLOOD_NO_VERDICT_CACHE=1
  ./scripts/build --blood check
  ./scripts/build --blood lint
  ./scripts/build --blood test --engine native --timeout 20
  ./scripts/build
)
python3 -B -m unittest discover -s experiments/phase3 -v
python3 -B -m unittest discover -s experiments/phase8 -v
python3 -B -m unittest discover -s experiments/phase9 -v
```

For changes to memory boundaries or ownership, you can also run `./scripts/build --blood test --engine native --release --timeout 35 --asan` from the root. Replace the final option with `--ubsan`, `--guard`, or `--guard=underflow` for separate checks.

## Build a static Linux executable

Ubuntu 24.04 on x86_64 and arm64 is supported. The build selects the [Blood 0.0.30 musl target](https://github.com/anomalyco/blood/blob/v0.0.30/compiler/drive_core/toolchain/link_exec.blood#L133-L164) for the host CPU. Run `./scripts/build` in the Nix shell. The same `server/hakudo` handles plaintext loopback and authenticated TLS. There is no separate glibc release.

The [build script](../scripts/build) verifies the CPU and executable format with `readelf`. It rejects a dynamic loader, dynamic section or shared libraries. It checks startup with `--help` before replacing `server/hakudo`. An older executable can remain after a failed build. Run the [required checks](#required-pr-and-ci-checks) and the playback commands below to check actual behavior. Linux skips the macOS-only tests of `--resync 1`.

## Verify playback without a display

After building with `./scripts/check`, run this in the same development shell from the repository root. Choose an output directory that does not yet exist. These commands use the [same clients as CI](benchmarks/phase-9.md#ci-viewers).

```sh
work=$(mktemp -d)
python3 -B experiments/phase3/playback.py "$work/playback" --binary server/hakudo
python3 -B experiments/phase3/playback.py "$work/defaults" --binary server/hakudo --ffmpeg-defaults
python3 -B experiments/phase3/multistream.py "$work/multiple" --binary server/hakudo \
  --references "$work/playback/result.json" "$work/defaults/result.json"
python3 -B experiments/phase8/playback.py "$work/protected" --binary server/hakudo \
  --reference "$work/defaults/result.json"
viewer=ffplay
if [ "$(uname -s)" = Darwin ]; then viewer=ffmpeg; fi
python3 -B experiments/phase9/playback.py "$work/audio" --viewer "$viewer"
python3 -B experiments/phase9/playback.py "$work/audio-tls" --viewer "$viewer" \
  --tls --reverse --rate 44100 --mono --packet-size 300
python3 -B experiments/phase9/recovery.py "$work/audio-recovery"
python3 -B experiments/phase10/playback.py "$work/pull" --tls
python3 -B experiments/phase10/open_gop.py "$work/open-gop"
python3 -B experiments/phase10/playback.py "$work/hevc" --tls --codec h265
```

The first command uses the original `-bf 0 -pkt_size 1200` input. The second omits just these two overrides. It checks that the reference includes packets larger than 1,452 B, no packets larger than 1,472 B and at least one backwards step in presentation time. Each profile has its own reference.

In the [playback test](../experiments/phase3/playback.py), FFmpeg sends 240 frames of 720p H.264 video at 30 fps. Two FFplay viewers join midstream and decode 180 frames each. Both the direct reference and the live FFplay viewers use `-noframedrop` so that a scheduling delay cannot make the player skip late frames before the checksum filter. The test compares the full sequence of frame checksums against a direct decode without the relay. For the [direct reference](../experiments/phase2/interop.py), the probe sends the clip in a burst. Allow the clip duration plus eight seconds for FFplay to exit after the probe closes. A 180-frame reference at 30 fps has a 14-second deadline. SDL uses a dummy video driver, so the test does not assess display quality or playback smoothness.

The [simultaneous test](../experiments/phase3/multistream.py) runs the two profiles on `/live` and `/floor/camera-2` with one FFplay viewer each. It requires all four connections to overlap and both sets of 180 decoded frames to match their respective references. Use the two `result.json` files from the same environment in the order shown above. Omit `--references` to generate both references directly.

The [protected test](../experiments/phase8/playback.py) uses a separate client identity for each role and checks 180 ordered frames against the default FFmpeg reference. Omit `--reference` to generate its reference directly.

The [pull test](benchmarks/phase-10-pull.md) starts two Hakudo processes. FFmpeg publishes H.264 and AAC to the first one. The second pulls over loopback RTSP and serves an authenticated FFmpeg viewer over RTSPS. The test checks decoded video, audio and timestamps. Omit `--tls` for a plaintext viewer or add `--seconds 75` to exercise session keepalives. Use a fresh output directory for each run.

For a wider packet check outside CI, run `python3 -B experiments/phase10/hevc_packets.py "$work/hevc-packets"`. It compares RTP output across ten libx265 profiles, including 10-bit input. See the [test conditions](benchmarks/phase-10-h265.md#packet-forwarding).

The [H.265 recovery test](../experiments/phase10/open_gop.py) generates an open GOP, removes a picture, and compares the complete sequence of decoded frame checksums for an existing viewer and a late joiner against the direct decode. The last command checks [H.265 with AAC](benchmarks/phase-10-h265.md) using a protected FFmpeg viewer. Add `--viewer ffplay` for playback on dummy devices.

To compare [clock settings](rtsp-pull.md#check-audio-synchronization), add `--arrival-clock` to select the estimate on the pulled path. Use `--compare-clocks` to run two relays against the same source and compare both modes. Use `--rtcp-ms 10000` for the server's usual report interval. The short test defaults to 1,000 ms. The [MediaMTX comparison](benchmarks/phase-10-pull.md#when-the-source-clock-changes) includes direct playback, FFplay and publisher timing options. The [evidence tests](../experiments/phase10/test_evidence.py) check the saved offsets and audio intervals without running MediaMTX.

The two Phase 9 playback commands publish a flash and a tone each second. One viewer joins after publication starts. Linux CI uses FFplay with dummy outputs. macOS CI uses FFmpeg to decode both tracks to a null sink. To run FFplay on a physical Mac, omit the `--viewer` option. The first run uses 48 kHz stereo. The protected run publishes 44.1 kHz mono first and uses 300-byte RTP packets to exercise fragmentation. Each run lasts 16 seconds and checks all 420 video frames after the join, AAC continuity, and 13 interior flash and tone pairs. The [recovery test](../experiments/phase9/recovery.py) omits one AAC and one video packet, then checks decoding before and after reconnecting. See the [measurement record](benchmarks/phase-9.md) for the thresholds and separate 30-minute runs.

On success, look for `result.json` in each output directory. Each directory has its own `server.log`. The Phase 9 playback runs also write `publisher.log`, `ffplay.log` or `ffmpeg.log` for the viewer, `video.log`, `audio.log` and `offsets-us.json`. For plaintext single-stream tests, inspect `ffmpeg.log`, `first/ffplay.log` and `second/ffplay.log`. The protected run writes `$work/protected/ffmpeg.log` and `$work/protected/ffplay.log`. The simultaneous test keeps FFmpeg and FFplay logs together under `live/` and `floor/camera-2/`.

## Check stability and recovery

Follow the [Phase 5 procedure](benchmarks/phase-5-method.md) to measure continuous streaming, viewer turnover, slow and stalled reads, and recovery after load removal. To check the verdicts using only the saved summaries, run this from the repository root.

```sh
python3 -B experiments/phase5/criteria.py
```

To run just the [generated parser tests](../server/roundtrip_tests.blood) included in `./scripts/check`, use the command below. The Blood 0.0.30 VM tries 512 inputs for each of five properties covering RTSP, H.264 and H.265 RTP, RTCP and SDP.

```sh
(
  BLOOD_JOBS=1 BLOOD_TEST_TIMEOUT_MS=30000 BLOOD_NO_VERDICT_CACHE=1 \
    ./scripts/build --blood test --tag roundtrip --engine vm --fuzz 512
)
```

The [distribution checks](release.md) cover standalone deployment, removal, playback with 2 viewers, the short comparison, and what to record.

## Compare with MediaMTX

Follow the [Phase 4 procedure](benchmarks/phase-4-method.md) to measure normal streaming, slow and stalled reads, reconnections, and decoding with FFmpeg. To recompute the main comparison and the [additional tests of packet timing within a frame](benchmarks/phase-4-pacing.md), run these commands from the repository root.

```sh
python3 -B experiments/phase4/results.py docs/benchmarks/phase-4/main
python3 -B experiments/phase4/pacing_report.py docs/benchmarks/phase-4/pacing
python3 -B experiments/phase4/pacing_report.py docs/benchmarks/phase-4/pacing-500
```

For the [comparison after the connection limit changed](benchmarks/phase-5-comparison.md), use the same analysis code for the initial run and the repeat run separately. The last command regenerates the [table of all conditions](benchmarks/phase-5/ranges.md), including inconclusive trials.

```sh
python3 -B experiments/phase4/results.py docs/benchmarks/phase-5/initial
python3 -B experiments/phase4/results.py docs/benchmarks/phase-5/comparison
python3 -B experiments/phase5/comparison.py docs/benchmarks/phase-5
```

## Check real clients and the load generator on a Mac mini

We used these steps for [Phase 3 streaming](benchmarks/phase-3.md) and [regression checks after optimization](benchmarks/phase-4.md#regression-tests-after-optimization). Run `./scripts/check` first and finish any heavy builds or other load tests. You need `ulimit -n` of at least 164. Alongside FFmpeg and FFplay, install MediaMTX using the [official binary instructions from Phase 2](benchmarks/phase-2-method.md#rerun-the-tests-on-a-mac). Set `mtx` to its path.

```sh
(
  set -eu
  mtx=/path/to/mediamtx
  work=$(mktemp -d)
  echo "$work"
  python3 -B experiments/phase3/playback.py "$work/playback"
  python3 -B experiments/phase3/playback.py "$work/defaults" --ffmpeg-defaults
  python3 -B experiments/phase3/multistream.py "$work/multiple" \
    --references "$work/playback/result.json" "$work/defaults/result.json"
  python3 -B experiments/phase3/recovery.py "$work/recovery"
  python3 -B experiments/phase3/load.py "$work/load" --mediamtx "$mtx"
)
```

- [playback.py](../experiments/phase3/playback.py) starts 2 FFplay viewers during a real-time FFmpeg stream. It uses the SDL dummy video driver and compares the checksum of each decoded frame against a direct decode.
- [recovery.py](../experiments/phase3/recovery.py) tests reconnection after a planned departure, slow reads, and stalled reads 3 times each. After observing a disconnection in the log, it waits 100 ms and starts a new FFplay process once. Pass `--rounds 1` for 1 trial of each case.
- [load.py](../experiments/phase3/load.py) captures the same video and checks it against the Phase 2 input before building the Go load generator. It tests steady-rate decoding, midstream joins, and planned reconnections on both servers. It also tests Hakudo with 1, 10, and 100 normal viewers and with 5 of 100 viewers reading slowly or stopping. Omit `--mediamtx` and its path to test only Hakudo. Use `--cases 1` for a short check.

Choose a fresh output directory each time. The scripts write summaries to `playback/result.json`, `defaults/result.json`, `multiple/result.json`, `recovery/result.json`, and `load/summary.json`. If a trial fails, check its `server.log`, `ffmpeg.log`, `ffplay.log`, `sessions.json`, and `result.json`. Repeat measurements on both servers when the procedure or measurement code changes.

## Verify Phase 2 results and tools

To check the CSV files without repeating the measurements, run these commands from the root. They show the main and FFplay results, the viewer count sweep, and the alternating comparison of parallelism 1 and 2, in that order.

```sh
python3 experiments/phase2/report.py docs/benchmarks
python3 experiments/phase2/report.py docs/benchmarks/phase-2-scale
python3 experiments/phase2/report.py docs/benchmarks/phase-2-paired
```

The current code can recompute results from the saved CSV files. Recreating the CSV files from raw data with `report.py --export` requires the sources used for measurement. The `f307ae8` identifier in the [Phase 2 records](benchmarks/phase-2-method.md#rerun-the-tests-on-a-mac) refers to the history before the rename.

Run the following tests for the measurement tools. The Go race detector requires cgo. Linux skips tests that measure real macOS processes.

```sh
(
  set -e
  cd experiments/phase2
  go vet ./...
  go test -race ./...
  python3 -B -m unittest -v
)
```

The [measurement and reproduction guide](benchmarks/phase-2-method.md) covers obtaining the verified MediaMTX build, checking a single connection, running all conditions, and testing FFmpeg and FFplay interoperability. Go is used for generating load and is excluded from the Hakudo distribution.

## Check the Phase 1 prototype

Run this command from the repository root on a trusted, single-user Mac. The prototype listens briefly on loopback. Run it separately from load tests and heavy builds.

```sh
python3 experiments/phase1/verify.py
```

See the [Blood verification steps](research/blood.md). We tested with Python 3.14.6 and no external Python packages. For the current compiler, see the [setup instructions](#tools-and-test-environments). The [distribution study](research/distribution.md) covers the original 0.0.26 prototype. To run only the tests, use the following commands.

```sh
(
  cd experiments/phase1 &&
  BLOOD_THREADS=2 BLOOD_NO_VERDICT_CACHE=1 blood --frozen test --engine native --timeout 10
)
```

With FFmpeg and FFplay installed, the following command checks [RTSP request order and decoding](research/rtsp.md). To compare packets for 2 viewers with MediaMTX, follow the [configuration and startup instructions](research/relay-observation.md).

```sh
python3 experiments/phase1/rtsp-probe.py --pkt-size 1200
python3 experiments/phase1/rtsp-probe.py --pkt-size 1200 --late --bye
```

## Test the development environment on its own

Run this example in a terminal on the Mac mini. It creates a sample in a temporary directory, leaving the repository untouched. No video tools are required.

```sh
(
  set -e
  blood --version
  workdir=$(mktemp -d)
  cd "$workdir"
  blood new hello
  cd hello
  blood check
  blood lint
  blood test
  blood build
  blood build --release
  blood run
)
```

With Blood 0.0.30, 1 test passes and the final line reads `hello from hello`. When the commands in parentheses finish, the shell returns to the original directory.

## Command reference

Run these general Blood commands in a directory containing `package.blood`. The Phase 1 prototype uses real sockets, so use the native test command above for that package.

| Command | Purpose |
| --- | --- |
| `blood check` | Check types and ownership. |
| `blood lint` | Find problems with static analysis. |
| `blood test` | Run package tests. |
| `blood build` | Build an executable. |
| `blood build --release` | Build for release. |
| `blood run` | Build and run. |

## Troubleshooting

- If the shell cannot find `blood`, check `command -v blood`. Reopen the [development shell](#set-up-the-development-environment-with-nix) or add the [manually extracted directory](#install-blood-manually) to `PATH`.
- If Blood cannot find a package, check your directory with `pwd` and `ls package.blood`.
- If Blood warns that it cannot write to the cache, try a writable temporary directory with `BLOOD_CACHE_DIR="$(mktemp -d)" blood build --release`.
