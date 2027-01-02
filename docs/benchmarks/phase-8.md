# Phase 8 verification

[Phase plan](../phases/08-protected-access.md) · [Design](../decisions/0017-protected-access.md) · [Operator guide](../protected-access.md) · [Transport probes](../research/protected-access.md) · [Frame progress](../relay.md#monitor-frame-progress)

## Integrated checks

On 2027-01-02 JST the code at `4cb9531` used Blood 0.0.30 and static OpenSSL 3.5.9. Each platform used the same executable for plaintext and protected traffic. The [earlier local checks](#local-regression-checks) and [size probe](#cost-of-including-openssl-in-the-executable) below predate integration.

| Local environment | Bytes | SHA-256 | Runtime inspection |
| --- | ---: | --- | --- |
| Mac mini, macOS 27.3.1 arm64 | 5,100,243 | `5dc4a6231764c886f433daf2198a7449f472dc20de56834c4161dc28a0a76ec8` | Only `/usr/lib/libSystem.B.dylib` in `otool -L`. The [standalone install and removal check](../release.md#run-the-combined-check) passed. |
| Ubuntu 24.04 arm64 container on that Mac | 5,675,576 | `c7af9035dcfc109e08989014426a74566bf9e779ac36faadf90f0d7e263156eb` | Static musl executable. No interpreter, dynamic section or needed libraries in `readelf`. |

### Access and delivery

- The [required suite](../development.md#required-pr-and-ci-checks) passed on both platforms with the expected Linux exclusions for macOS process counters and resync. On the Mac we also ran the 81 native tests and all 12 [protected connection tests](../../experiments/phase8/test_access.py) in separate AddressSanitizer and UndefinedBehaviorSanitizer builds. These checks exercise the relay. The prebuilt OpenSSL archives were unchanged.
- Both builds rejected incomplete access configuration, wrong credentials, TLS 1.2, plaintext on the protected port and unauthorized roles or paths. A slow handshake consumed a slot and timed out. The tests also cover a slow viewer, replacement while 10 multi-record frames drain, and grants changing only on restart.
- In [headless playback](../development.md#verify-playback-without-a-display) the two single-path profiles, two simultaneous streams and an authenticated stream each matched the ordered direct reference for all 180 frames per viewer. We ran the [operator example](../protected-access.md) on the Mac with an ephemeral port and dummy display. The generated fingerprints matched the grants. A wrong path and a wrong role both produced `403`.
- We repeated the [100-publication test](#many-active-publications) with protected access on both systems. A publisher identity and a viewer identity shared 200 path-specific grants. We checked each numeric ID and generation. Only ID 18 stalled. It recovered after half the paths closed. All 200 connections closed on each system. Both stopped with zero outstanding references, reservations, queued packets and dropped log records.
- In a separate test three Linux arm64 containers had different private IPs on an internal bridge with no published ports. The server container used the standalone executable and its four configuration files. FFmpeg sent 240 frames over RTSPS. FFplay received 180 ordered frames matching direct decode. All 14 health records carried ID 1. This checks routing across network interfaces in a VM. We have no playback or throughput result from two physical machines on a LAN.

### Local playback and recovery after integration

We repeated the [Phase 3 client tests](../development.md#check-real-clients-and-the-load-generator-on-a-mac-mini) on the Mac mini with default plaintext settings. The [new packet counts](phase-8/clients.csv) match the [Phase 7 counts](phase-7/clients.csv) row for row. MediaMTX v1.23.0 supplied the local decode, late join and reconnect reference. The MediaMTX viewer received the 166 packets before the next IDR that Hakudo deliberately skipped on join or reconnect. Both delivered all 3,625 packets from that IDR onward.

Normal viewers received all packets in each test. In the slow and stalled cases all five restricted readers disconnected on `queue_timeout`. Each restricted group received 3,490 of 22,640 expected packets. Hakudo returned to six file descriptors in every case. In [three recovery rounds](phase-8/recovery.json), a test client relaunched FFplay after a planned close, slow reads or a stall. All nine attempts matched the remaining reference frames on the first retry. We did not repeat the historical endurance test.

### Admission with default limits

On the Mac we opened authenticated clients sequentially with a soft file descriptor limit of 2,048, default server limits and one path. In **all five trials**, a publisher and 435 viewers connected. The next socket was refused with `memory_limit`. Each viewer checked 30 synthetic 1,200-byte RTP packets. We replaced one viewer and all 435 checked the next packet. The server's FD count went from 6 to 442 and back to 6.

The [startup reservation](../relay.md#how-the-reservations-work) of 5,289,376 B, one frame reservation of 346,952 B, 436 connections at 140,288 B each and one handshake at 262,144 B sum to the measured peak reservation of 67,064,040 B. The default 64 MiB leaves 44,824 B at that point. This is an admission example with small control messages. Simultaneous handshakes, larger inputs, different settings or more paths can change the count. It is neither a hard viewer limit nor a sustained streaming test.

## Protected delivery with 1,000 viewers

On 2027-01-02 JST we used one Apple Silicon executable for both modes on a Mac mini (M4 Pro, 14 cores, macOS 27.3.1). We compared default RTSP with TLS 1.3 and client certificates over IPv4 loopback. The relay ran alone in its process. The Go publisher and viewers shared a second process on the same Mac.

### Results

All [ten trials](phase-8/runs.csv) passed. Every viewer received all 4,528 measured packets in every trial. All 4,528,000 deliveries per trial arrived before drain. No measured packet took longer than one frame period. The table gives the median and range of the five trial values per mode.

| Mode | Relay CPU (% of one core) | Peak RSS (MiB) | Pooled RTP p99 (ms) |
| --- | ---: | ---: | ---: |
| Local RTSP | 17.637 [17.189–17.901] | 12.406 [12.391–12.453] | 12.884 [12.604–12.941] |
| Mutual TLS | 25.383 [25.195–25.604] | 71.406 [71.297–71.422] | 16.368 [15.669–16.787] |

With TLS, the medians rose by 7.75 percentage points of one CPU core, 59.00 MiB and 3.48 ms. The process reservation peaked at 146,465,848 B with TLS, above even the 128 MiB used for [Phase 7](phase-7.md#method). We measured neither maximum capacity nor authenticated MediaMTX performance.

### Method

The [driver](../../experiments/phase8/compare.py) reuses the [Phase 7 method](phase-7.md#method) for one publisher and 1,000 viewers on `/live`. Both modes use `--max-connections 1100 --stream-bytes 33554432 --process-bytes 268435456`, an ephemeral port, default queues, health logging off and a soft FD limit of 2,048. The TLS case adds a disposable CA, a server certificate and two separate client identities, one shared by the viewers. Each viewer has its own TLS connection. The load generator verifies the server and the relay checks the grant for each operation.

Each of five pairs uses a fresh relay per mode and reverses order from the previous pair. We ran one test at a time. The generator checks all RTP bytes and order, including warm-up, with the negotiated SSRC. It sends complete frames in bursts at 30 fps, using the same 720p H.264 capture at a 2 Mbit/s target with an IDR every 60 frames. After all clients connect, 4 seconds warm up the relay. The following 20 seconds supply 4,528 measured packets per viewer. A final 2 seconds allow for drain.

- CPU measures the relay process, with one fully occupied core equal to 100%. Peak RSS is the highest sample during the 20 seconds. Handshake time and memory peaks during connection setup are outside that window.
- The pooled RTP p99 measures time from the publisher starting a frame write to a viewer reading a complete packet. It includes the clients, TLS work at both ends, scheduling and loopback. It excludes decoding and display. The `OverFrame` column counts packets that took more than 33.33 ms.
- The [checks](../../experiments/phase7/results.py) require every measured packet and byte, at least 99.9% of bytes before drain, release of file descriptors and reservations within both budgets. We also check trial duration, send lag, sampling gaps, load generator CPU and overall host load. The [metadata](phase-8/metadata.json) includes tool versions, limits and input, binary and source hashes.

We collected 194 or 195 samples per trial. The longest gap was 110.21 ms. The largest send lag was 2.33 ms. Host CPU averaged at most 13.34% in any trial and generator CPU at most 92.76% of one core with `GOMAXPROCS=14`. The relay returned from 1,007 FDs to its starting count of 6. We rechecked the [saved trials](../../experiments/phase8/test_compare.py) and separately matched all 40 trials, including tuning, to raw sample windows and server logs.

### Why memory and delay changed

Separate four-second macOS samples of the initial implementation with these 1,000 viewers showed time in socket writes in both modes and additional encryption and copying work in the TLS case. We tested two hypotheses independently of the final comparison. All [30 tuning runs](phase-8/tuning.csv) used the same authenticated workload, input and load generator as each other on this Mac. Each group used five rounds and reversed the order every round. The table shows medians across the five trials of each build.

| Group | Build | CPU (%) | Peak RSS (MiB) | RTP p99 (ms) |
| --- | --- | ---: | ---: | ---: |
| Socket | Initial (`standard`) | 26.56 | 113.30 | 31.66 |
| Socket | TCP_NODELAY only (`nodelay`) | 26.76 | 113.17 | 32.60 |
| Socket | TCP_NODELAY and buffer release (`both`) | 26.40 | 71.38 | 32.42 |
| Socket | Release idle buffers (`release`) | 26.27 | 71.38 | 32.20 |
| Frame | Release idle buffers only (`release`) | 26.17 | 71.47 | 31.91 |
| Frame | Release buffers and continue the batch (`batch`) | 25.64 | 71.31 | 16.17 |

- **Socket settings.** Starting with `8b19aaa`, we tried TCP_NODELAY on accepted TLS sockets and [SSL_MODE_RELEASE_BUFFERS](https://docs.openssl.org/3.5/man3/SSL_CTX_set_mode/) on the server context separately and together. Releasing idle TLS buffers reduced peak RSS in all five rounds. We kept that setting. Disabling Nagle's algorithm yielded no consistent delay improvement.
- **Large frames.** The initial implementation sent the first 16 KiB of a staged frame in one TLS write, then returned to packet-sized writes on a later turn. With idle buffer release held constant, the [final write loop](../../server/queue.blood) continues across TLS records until the batch ends, it needs another socket event or it reaches the turn limit. It keeps the pending record stable for a retry even when another viewer uses the shared frame buffer.
- In the second series p99 fell from 31.57–32.27 ms to 15.88–16.50 ms. The number of packets taking longer than one frame period fell from 26,273–33,869 per trial to zero. This is an effect of batching on this traffic pattern. Delivery on a physical LAN or with other packet spacing may differ.

### Repeat the delivery checks

Recompute the final series from the repository root with Python 3.11 or later.

```sh
python3 -B experiments/phase8/compare.py docs/benchmarks/phase-8 --summarize
```

For a fresh comparison on an Apple Silicon Mac, use the [development shell](../development.md#set-up-the-development-environment-with-nix), stop other load tests and builds, and run the following. This workload stays on loopback. Use `--rounds 1` only to check the setup. Keep interrupted or invalid trials in their original directory and start a new series.

```sh
(
  set -eu
  ulimit -Sn 2048
  ./scripts/build
  work=$(mktemp -d)
  python3 -B experiments/phase8/compare.py "$work/pairs"
)
```

## Local regression checks

Before adding TLS to the listener, we checked the local relay with the Phase 8 health changes and the permission table on 2027-01-02 JST. The table had no effect on the local listener. Blood 0.0.30 built the macOS arm64 release executable on the Mac mini and both Ubuntu 24.04 arm64 variants in an isolated container. Each test used `127.0.0.1`.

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
