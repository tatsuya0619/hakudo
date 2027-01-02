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
