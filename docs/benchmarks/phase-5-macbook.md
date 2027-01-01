# MacBook Air build and short comparison with 100 viewers

**The source build, standalone deployment, playback, and removal all passed.** The short comparison of MediaMTX and [Hakudo under its former name, myaku](../decisions/0011-hakudo.md#historical-test-records), met the delivery and measurement criteria in all 4 conditions on the first attempt. Each condition ran once to verify the procedure. These trials are separate from the [main Mac mini comparison](phase-5-comparison.md).

Codex ran the tests on the MacBook Air on 2027-01-01 JST. According to the device report `myaku-5c3f39e-macbook-compare.txt`, it recomputed the results from CSV files on that machine and checked the verdicts against delivery counts and resource samples. This page summarizes the report. The raw logs and CSV files are not included.

## Environment and procedure

| Item | Conditions |
| --- | --- |
| Machine | MacBook Air (Mac16,12), Apple M4, 10 cores, 16 GiB. On battery power before the test. |
| OS | macOS 27.3.1 (26C91), arm64. File descriptor limit of 1,048,575 for the test processes. |
| Build | Blood 0.0.26, Command Line Tools 27.3, SDK 27.3, ld 27200.0 |
| Test tools | Python 3.14.10, Go 1.27.4, FFmpeg and FFplay 9.0.2, MediaMTX v1.23.0 darwin_arm64 |

We extracted the older revision `5c3f39e` with `git archive` and verified the official [Blood](../research/distribution.md#environment-for-reproduction) and [MediaMTX](../release.md#compare-with-mediamtx) distributions. The system Python 3.9.6 lacks `zip(strict=True)` and `itertools.pairwise`, so the test `PATH` selected 3.14.10. We set `mtx` to the executable path and ran the following command at the root of the extracted tree.

```sh
python3 -B experiments/phase5/try_mac.py --mediamtx "$mtx"
```

## Build and runtime dependencies

We ran `blood --frozen build --release` with an empty cache, `BLOOD_THREADS=2`, and `BLOOD_JOBS=1`. A second build in a separate directory with another empty cache matched the first byte for byte.

- The server consisted of 1 Mach-O arm64 executable, `myaku`, 603,554 B, with minimum OS set to 15.0. Its ad hoc signature passed `codesign --verify --strict`. The SHA-256 was `a337a88bf16610247eeba8c29e0538420bcc66850e57481d1930b04099e52df0`.
- The contents of `server/` matched across `34cfeb8` in the [earlier test ZIP](../release.md#playback-on-a-macbook-air) and `5c3f39e` in this test. All executable code and data sections matched between the Mac mini and MacBook Air builds. The files differed in 51 bytes. The linker version (27106.1 and 27200.0) accounted for 3 bytes, the UUID for 16 bytes, and a hash in the signature for 32 bytes.
- We placed only the executable in an empty directory and used `PATH=/usr/bin:/bin`. We ran it normally and again with dynamic library logging. The sole direct link was `/usr/lib/libSystem.B.dylib`. All 81 other loaded files were under `/usr/lib/`. No fork or exec notifications arrived after monitoring started.
- Both runs listened only on `127.0.0.1`. When one of the two viewers reset its connection, the other kept receiving data. Each run released 3 connections and exited with code 0 on SIGTERM. We removed the test executable and installation directory.

## Decoding with FFplay

Two FFplay viewers joined a 240-frame H.264 stream at 1280×720 and 30 fps. Each decoded 180 frames. The ordered checksums matched the direct decode, with SHA-256 `0b21618e867bc38eec5a60da7f6a0881573ce3c7d2e4cfabc8ff641e44793b19`. The times from startup to the first decode were 2.275 and 2.273 seconds. This test used SDL dummy output. In the [earlier ZIP diagnostic run](../release.md#playback-on-a-macbook-air), FFplay logged `fd=2` during Metal rendering. The cause remains unknown.

## Short comparison with 100 viewers

The test used RTSP/TCP on `127.0.0.1` with 1 publisher and 1 path. The stream used H.264 at 720p, 30 fps, a target of 2 Mbit/s, and GOP 60. The 100 normal viewers had a 4-second warm-up, a 20-second measurement window, and 2 seconds to drain. MediaMTX used `writeQueueSize=64` and `writeTimeout=10s`. Every condition used the same load generator executable with `GOMAXPROCS=14`.

| Order | Server | CPU | Peak RSS | RTP p99 |
| ---: | --- | ---: | ---: | ---: |
| 1 | MediaMTX, parallelism 1 | 17.354% | 49.141 MiB | 8.574 ms |
| 2 | Default myaku | 3.542% | 3.203 MiB | 1.701 ms |
| 3 | myaku `--resync 1` | 3.500% | 3.219 MiB | 1.755 ms |
| 4 | MediaMTX, parallelism 2 | 19.517% | 49.375 MiB | 5.243 ms |

CPU is server process utilization with 1 core at 100%. Peak RSS is the maximum of samples taken roughly every 100 ms. RTP p99 pools the 100 viewers' times from just before the publisher writes a frame until the viewer finishes reading each RTP packet. It excludes decoding and display.

- **All 4 conditions passed delivery checks.** Each delivered all 452,800 packets (4,528 × 100 viewers, 509,133,300 B) within the measurement window. Counts were 0 for missing packets, duplicates, reordering, disconnections, failed sends, reported drops, and skipped frames. In every condition, 0 packets arrived after measurement and 0 took longer than 1 frame period. During warm-up, each MediaMTX configuration missed 100 deliveries and each myaku configuration missed 0.
- **All 4 conditions met the [measurement criteria](phase-4-method.md#evaluate-delivery-quality-and-load).** The largest values across conditions were 14.868 ms send lag, 13.863% host CPU, 120.363 ms between samples, and 17.107% load generator CPU.
- The SHA-256 hashes for normalized RTP and 17 measurement source files matched the [short Mac mini comparison](phase-5/try-mac/repeat/metadata.json). The Go load generator hash differed. We could not compare the metadata embedded in the MacBook Air build, so the cause of the difference between machines remains open.

In this run, both myaku configurations had lower CPU use, peak RSS, and RTP p99 than both MediaMTX configurations. A single run cannot establish variability or a performance advantage. MacBook Air checks still outstanding include the 1,000-viewer main comparison, endurance, operation without development tools, and reproduction by someone outside the team.

## Procedure changes and follow-up on the Mac mini

After the MacBook Air test, we revised the [verification procedure](../release.md#run-the-combined-check) in `4775eb9` and checked it on the Mac mini (M4 Pro, macOS 27.3.1). The server, measurement conditions, and pass criteria stayed the same.

- With Python 3.9.6, the [combined check](../release.md#run-the-combined-check) printed the required version and stopped before building. With 3.10.22, decoding with 2 FFplay viewers and all 4 short comparisons passed on the first attempt. The [full suite](../development.md#required-pr-and-ci-checks) stopped at the prerequisite check with 3.10.22 and passed with 3.11.18.
- We built the same load generator with Go 1.27.4 in a Git worktree and a `git archive` snapshot. Even with `-trimpath`, the executables differed. The output of `go version -m` showed that only the worktree build embedded a Git revision. Adding `-buildvcs=false` to the [build procedure](../../experiments/phase2/run.py) produced identical executables. The load generator used for the short comparison had SHA-256 `b0c10d0df7ca260bda7e8daed118a72de85232136904b081a2197d1fbf3a5ad2`.
