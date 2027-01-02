# Phase 8 verification

[Phase plan](../phases/08-protected-access.md) · [Transport probes](../research/protected-access.md) · [Frame progress](../relay.md#monitor-frame-progress)

## Local regression checks

On 2027-01-02 JST we checked the local relay with the Phase 8 health changes and the permission table. The table had no effect on the local listener. Blood 0.0.30 built the macOS arm64 release executable on the Mac mini and both Ubuntu 24.04 arm64 variants in an isolated container. Each test used `127.0.0.1`.

- The [required checks](../development.md#required-pr-and-ci-checks) passed on both systems. Linux skipped the macOS process counters and optional resync tests. The Linux musl executable passed the same applicable TCP tests as the glibc executable.
- On each build, two FFplay 9.0.2 viewers decoded 180 frames each with the original FFmpeg settings and again with the defaults. With both streams playing at once, each viewer matched the ordered checksums from its own reference. Each build used its platform's direct decode.
- We repeated the tests for silent publishers, stalled input and recovery, replacement during drain and a full log pipe five times on each system. The [TCP suite](../../experiments/phase3/test_relay.py) checks that a stream receiving duplicate packets can stall while its neighbor keeps playing.

### Many active publications

We connected one publisher and one viewer to each of 100 distinct local paths on the Mac and the Linux musl build. Each run used `--max-connections 256 --process-bytes 167772160 --health-ms 150`. We used the [test RTP packets](../../experiments/phase3/wire.py) with a different SSRC for each publisher. We matched the client's source port to its connection token and used that token as the generation in the health log.

1. Send 11 complete frames to each path. Check the packets each viewer receives.
2. Pause input on the 18th path for 27 more rounds. Keep sending on the other paths. Leave about 22 ms between rounds.
3. Check each generation's latest snapshot. Only the paused generation should report `stalled`.
4. End every other publisher, starting with the first. Resume the paused publisher and send another 17 rounds on the 50 remaining paths. Check the packets and verify that all 50 report `flowing` with one viewer each.
5. End the remaining publications and stop the process.

Both runs identified only the paused generation and reported its recovery. All 200 connections closed. At shutdown, both builds had zero outstanding packet references, queued entries, reservations and dropped log records. No stream name appeared in either log. This short synthetic test checks accounting and progress. It does not estimate network capacity.

### Delivery and reconnection on the Mac mini

The [Phase 3 procedure](../development.md#check-real-clients-and-the-load-generator-on-a-mac-mini) ran once per load condition with health logging off. We used the same [720p H.264 input and timing](phase-3.md#normal-streams-and-the-effects-of-slow-and-stopped-reads), with MediaMTX v1.23.0 as the decode and join reference. The local release executable had SHA-256 `df79676e62e29ea556a35bfea8ade1495da421cdb32d61329e19220b3c1a3bd8`.

| Case | Normal viewers | RTP packets received / expected by normal viewers |
| --- | ---: | ---: |
| All reading normally | 1 | 4,528 / 4,528 |
| All reading normally | 10 | 45,280 / 45,280 |
| All reading normally | 100 | 452,800 / 452,800 |
| One late join | 99 | 448,272 / 448,272 |
| One planned reconnect | 99 | 448,272 / 448,272 |
| Five slow readers | 95 | 430,160 / 430,160 |
| Five stalled readers | 95 | 430,160 / 430,160 |

Normal viewers had no duplicates, reordering or unexpected disconnects. In both the join and reconnect cases, the affected viewer skipped 166 packets while waiting for a complete keyframe and received all 3,625 packets from that keyframe onward. All five restricted viewers disconnected with `queue_timeout` in each restricted-read case. File descriptor counts returned to six in each case.

In three separate recovery trials, the test started a new FFplay process after each planned disconnect, slow-read timeout and stalled-read timeout. All nine attempts decoded the expected remaining frames on the first try. The test initiated each reconnect.

## Cost of including OpenSSL in the executable

On 2027-01-02 JST we built two copies of the same relay at `283ddd8` with Blood 0.0.30. One copy had an extra command-line option that ran the [OpenSSL 3.5.9 context probe](../research/protected-access.md#build-probes) and exited. Normal startup skipped the probe. We alternated five release builds of each variant on each platform using `blood --frozen build --release` and added `--target aarch64-unknown-linux-musl` on Linux. File lengths were consistent across all five pairs.

| Target | Local relay (bytes) | With static OpenSSL (bytes) | Increase (bytes) |
| --- | ---: | ---: | ---: |
| macOS arm64 | 452,373 | 5,048,293 | 4,595,920 |
| Linux arm64 musl | 443,096 | 5,648,144 | 5,205,048 |

On macOS, replacing the probe body with a C function returning 1 reduced the file to 452,421 bytes. The linker map for the real probe attributed about 3.56 MB of live symbols to `libcrypto` and 0.58 MB to `libssl`. Symbol sizes exclude some file contents such as link metadata and padding. Both macOS executables linked dynamically only to `libSystem`. Neither Linux executable had a dynamic section.

### Resident memory with TLS inactive

We ran ten pairs of fresh processes on the Mac mini (macOS 27.3.1), reversing the order in each successive pair. Each process used the default limits on loopback. We sampled the [server's resident set size](../../experiments/phase2/macos.py) after startup and again with one publisher and 100 viewers still connected after forwarding 30 synthetic 1,200-byte [RTP packets](../../experiments/phase3/wire.py) over plaintext TCP. Each viewer checked every packet. At each point we waited 80 ms, then took the median of three readings spaced 25 ms apart. The table shows the median across runs and the range of paired differences.

| Sample point | Local relay (KiB) | With static OpenSSL (KiB) | Paired increase (KiB), median [range] |
| --- | ---: | ---: | ---: |
| Waiting for clients | 1,952 | 2,064 | 112 [112–128] |
| After forwarding to 100 viewers | 3,184 | 3,296 | 112 [80–128] |

These are snapshots with TLS inactive. They do not measure peak memory, the cost of establishing or maintaining encrypted connections, or the size of a complete RTSPS implementation.
