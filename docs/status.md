# Project status

**Hakudo is an experimental RTSP relay.** Build it from source to share multiple [H.264 or H.265 streams](relay.md#video-formats) with optional [AAC audio](../README.md#publish-with-aac-audio) on the same host or over [mutually authenticated TLS on a controlled private LAN](protected-access.md). See the [source publication checks](release.md#source-publication), [current limits](relay.md), and [development priorities](roadmap.md#next-steps).

[Nix and CI](decisions/0013-linux-playback.md) cover Apple Silicon Macs and Ubuntu 24.04 on x86_64 and arm64. For PRs targeting `main` and pushes to `main`, each platform [builds and tests the server](development.md#required-pr-and-ci-checks) and [verifies decoded audio and video in both modes](development.md#verify-playback-without-a-display). Binary distribution is on hold. See the [README](../README.md) to try the source build.

## Phase 10, H.265 video

The [H.265 implementation](phases/10-h265.md) is ready for review. Each path accepts one video track with optional AAC-LC. Pushed and pulled streams share the [same packet delivery code](decisions/0020-h265.md). Try the [mixed H.264 and H.265 example](../README.md#add-a-second-stream). Viewers must be able to decode the chosen format.

The [loopback checks](benchmarks/phase-10-h265.md) covered ten encoder settings, two simultaneous codecs, open GOP recovery and protected playback with AAC from Hakudo and MediaMTX. A late joiner and an existing viewer recovering from loss decoded the expected frames through two relays. When MediaMTX replaced the source timestamps, [H.265 with B-frames and AAC failed the timing check](benchmarks/phase-10-h265.md#timing) in direct playback and with the default sender clock. Preserving the original timestamps or opting into `clock=arrival` passed on this network. The [limits](relay.md#video-formats) include fixed parameter sets and a single video layer. Real cameras and upstream LAN timing remain untested.

## Phase 10, RTSP pull

The [pull implementation](phases/10-rtsp-pull.md) merged in [PR #8](https://github.com/tatsuya0619/hakudo/pull/8). Use [`--pulls FILE`](rtsp-pull.md) to map a trusted RTSP source to a local path. The relay reserves each path, connects before any viewer arrives and retries after source loss. Viewers must reopen that path after it returns. Incoming client authentication stays in place. The outgoing connection uses plaintext RTSP on loopback or an isolated private IPv4 network.

The [loopback checks](benchmarks/phase-10-pull.md) use Hakudo and MediaMTX as sources. They cover decoded H.264 with AAC, protected viewing and reconnects. The relay now limits [changes to A/V timing](benchmarks/phase-10-pull.md#when-the-source-clock-changes) for active pull viewers. Verify [the initial offset](rtsp-pull.md#check-audio-synchronization) with your source. A source that replaces the original timestamps can opt into `clock=arrival`. Other sources still use sender reports by default. We have not tested a physical camera or an upstream LAN connection.

## Phase 9

[Phase 9](phases/09-audio.md) merged in [PR #7](https://github.com/tatsuya0619/hakudo/pull/7) and added one optional [AAC-LC track](relay.md#aac-audio) alongside H.264. Publishers can send mono or stereo at 44.1 or 48 kHz. Viewers can request either track or both. The same path grant covers both tracks. Existing video-only commands still work. The [client probes](research/audio.md) explain why the [accepted scope](decisions/0018-aac.md) leaves Opus for a separate change.

In [two 30-minute loopback runs](benchmarks/phase-9.md#thirty-minute-runs), FFplay decoded all 1,797 interior flash and tone pairs per run. The largest difference between the decoded timestamps was 0.071 ms. With dummy audio output, FFplay finished 48.32 seconds after publication ended using its default audio clock and 1.405 seconds after publication ended using the video clock. See the [player control](benchmarks/phase-9.md#playback-clock-control) before interpreting these numbers. We have not measured physical speaker or display timing.

Both FFmpeg and FFplay decoded [all four audio formats](benchmarks/phase-9.md#ci-viewers) on the Mac mini. FFplay failed to exit on the hosted macOS runner during a short audio test. macOS CI checks both tracks with FFmpeg, while Linux CI uses FFplay. The cause of the hosted player's timeout remains open.

The [video-only regression checks](benchmarks/phase-9.md#video-only-regression-checks) matched the decoded reference on seven playback sessions and nine reconnects. All regular viewers received every expected packet in the seven Hakudo load checks. The mixed subscription test checks routing for 1,000 viewers. Sustained audio throughput at that scale remains unmeasured.

## Phase 8

The [Phase 8 implementation](phases/08-protected-access.md) was merged in [PR #6](https://github.com/tatsuya0619/hakudo/pull/6). One executable per OS and CPU includes OpenSSL 3.5.9. [ADR 0017](decisions/0017-protected-access.md) explains the choice. The default still accepts unauthenticated RTSP only on loopback. Set [all five access options](protected-access.md#start-the-relay) for RTSPS. A client needs a trusted certificate and a grant for the requested path and role. Restart the relay to change grants.

Enable [stream health](relay.md#monitor-frame-progress) with `--health-ms`. The [verification record](benchmarks/phase-8.md) covers a stalled publisher alongside 99 active ones, authenticated playback, denied clients, connection limits and the effect of TLS on delivery. In [five pairs of 1,000-viewer trials](benchmarks/phase-8.md#results) on the Mac mini, both modes delivered every packet. With TLS, median peak RSS reached 71.41 MiB and pooled RTP p99 reached 16.37 ms, compared with 12.41 MiB and 12.88 ms on local RTSP. We set the process budget to 256 MiB for both. The [default budget](benchmarks/phase-8.md#admission-with-default-limits) can reject connections well before the configured socket limit.

The [client probes](research/protected-access.md) use the pinned FFmpeg and FFplay builds. Tests on virtual interfaces do not establish performance on a physical LAN.

## Blood upgrade

We updated the server and the Phase 1 prototype to Blood 0.0.30. The relay keeps its configured memory limits and checks buffer capacities after allocation. See the [compatibility and load checks](benchmarks/blood-0-0-30.md) and the [updated reservation examples](relay.md#how-the-reservations-work).

## Phase 7

[Multiple streams](phases/07-multiple-streams.md) landed in [PR #4](https://github.com/tatsuya0619/hakudo/pull/4). [Publish a second stream](../README.md#add-a-second-stream) by changing the path on the same port. Phase 7 supported one publisher and one H.264 track per path. Viewers must reconnect to watch a replacement publisher. A different path can keep playing. [ADR 0016](decisions/0016-multiple-streams.md) explains how the process shares memory and schedules delivery.

In the [1,000-viewer comparison](benchmarks/phase-7.md) all packets arrived with one publisher and with 100. On the Mac mini the median peak RSS rose from 12.38 to 24.61 MiB. Pooled RTP p99 went from 12.81 to 13.01 ms. The 100-stream workload needs [higher connection and process limits](development.md#set-connection-and-memory-limits) than the defaults. We have only measured this workload in short runs.

## Phase 6

[H.264 compatibility and diagnostics](phases/06-h264-compatibility.md) landed in [PR #3](https://github.com/tatsuya0619/hakudo/pull/3). On the Mac mini, both midstream FFplay viewers matched all 180 reference frames with and without the B-frame and packet size overrides. See the [input and load checks](benchmarks/phase-6.md) and [decision record](decisions/0015-h264-compatibility.md).

At [1,000 viewers](benchmarks/phase-6.md#previous-build-and-phase-6-at-1000-viewers), both builds delivered every expected RTP packet in all 20 trials on the original input. Changes in median CPU usage and p99 latency went in opposite directions between the two series.

The [video-only example](../README.md#2-publish-with-ffmpeg) leaves both settings to FFmpeg. Use `-an` to omit sound. Check the [close reason](relay.md#input-diagnostics) for unsupported codecs, inconsistent SDP or packets that exceed a limit.

## What we have verified

On Ubuntu, we test TCP connections and decoding with the [static musl executable](development.md#build-a-static-linux-executable). Linux distribution remains undecided. The `--resync 1` experiment requires plaintext RTSP on macOS. Process performance measurements also require macOS. The Mac performance and endurance results below apply only to the tested Mac setups.

In the [Mac mini checks after the rename](release.md#checks-after-the-hakudo-rename), `hakudo` ran as a single executable. Both FFplay viewers matched the reference for all 180 frames. All 4 conditions in the [short comparison with 100 viewers](benchmarks/hakudo-smoke/summary.json) met the delivery and measurement criteria.

The following Phase 5 results [predate the rename](decisions/0011-hakudo.md#historical-test-records). Use the [saved records and instructions](benchmarks/phase-5-method.md) to recompute them.

**[An M4 MacBook Air completed the source build and short comparison](benchmarks/phase-5-macbook.md).** Both FFplay viewers matched the direct decode for all 180 frames. With 100 viewers reading at the normal rate, all 4 conditions had 0 missing packets during measurement. Each condition ran once, so treat the values as indicative. The developer also watched [video relayed by the Mac mini build](release.md#playback-on-a-macbook-air) in FFplay.

We ran the following stability tests and comparisons on `127.0.0.1` on a Mac mini (Apple M4 Pro, macOS 27.3.1). [Start and watch a stream](development.md#publish-and-watch-a-stream) · [Scope and logs](relay.md) · [Recovery](recovery.md)

- **All 1,000 viewers received every RTP packet for 2 hours.** The p99 in each 5-minute window ranged from 13.130 to 13.358 ms. Median resident set size (RSS) was 12.34 MiB in both the first and last 15 minutes. File descriptor (FD) counts and reservations returned to their idle values when all viewers left. RSS was still 12.34 MiB after 60 seconds.
- **While 950 viewers stayed connected, each of the other 50 reconnected 180 times.** Across 9,000 reconnections under the [test conditions](decisions/0008-phase-5-scope.md), no packets were missing from the first complete IDR frame onward.
- **The repeat run with 1,000 normal viewers met both the numerical targets and the stretch goal in the [short comparison after the connection limit changed](benchmarks/phase-5-comparison.md).** Median values for the default myaku configuration were 12.31 MiB peak RSS, 10.30 KiB additional RSS per viewer, 17.58% CPU, and 12.61 ms p99. MediaMTX with parallelism 2 reported drops for normal viewers in the initial normal run and the repeated slow and stalled runs. Those comparisons remain inconclusive.
- **The server disconnects slow or stalled viewers when the send queue hits a limit.** Each condition ran once, with 10 rounds of restricted reads lasting 16 seconds each. All 50 affected viewers disconnected every time. The 950 normal viewers received all expected data. All 5 viewers checked for decoding in each round received fresh video within 3 seconds of starting to reconnect. Automatic reconnection depends on the client.
- **[A second build on the same Mac](release.md#rebuild-from-source) reproduced the tested executable.** With the official Blood 0.0.26 toolchain and an empty cache, the result matched the 603,554 B binary byte for byte. We deployed 1 executable and observed only OS runtime dependencies. We also tested [forced termination, restart, and publisher shutdown](benchmarks/phase-5.md#failure-impact-and-recovery).

## Next decisions

1. Review the [video design](decisions/0020-h265.md) and [playback results](benchmarks/phase-10-h265.md). Choose a trusted camera for a compatibility check. Plan upstream authentication and encryption separately.
2. We checked the [Mac mini instructions](release.md#reproduction-from-the-instructions-alone) and ran automated checks on the MacBook Air before the rename. Next, have someone outside the team [build, play video, and run the short comparison](release.md#run-the-combined-check). [Record the results](release.md#what-to-record). A Mac without development tools remains untested.
3. The Mac build will use one executable, `hakudo`. Review the [required notices, signing, notarization, and distribution channel](release.md#decisions-before-distribution). The owner will decide separately whether to release v0.1.0.

## Connection count and memory budgets

- **We [removed the fixed cap](decisions/0009-connection-limits.md) and kept the default of 1,024.** The [TCP connection test](../experiments/phase3/test_relay.py) connected 1 publisher and 1,025 viewers. All viewers received RTP after the server rejected connection 1,027 and again after we replaced 1 viewer.
- **With [10,000 connection slots](development.md#set-connection-and-memory-limits), the memory budget alone could limit admission.** Before Phase 7 we tested 2 pairs of stream and total budgets. One used 6,901,456 B and 64 MiB. The other used 12 MiB and 15,179,856 B. Both rejected connection 1,027 with `memory_limit`. We have not measured sustained performance above 1,000 viewers.

## Phase 4 comparisons and limitations

These results refer to [myaku before the rename](decisions/0011-hakudo.md#historical-test-records).

- **With a publisher sending each frame in a burst, the relay met the numerical targets and the stretch goal for 1,000 normal viewers.** In the [5 sets used for the verdict](benchmarks/phase-4/main/runs.csv), default myaku recorded 12.30 MiB peak RSS, 10.30 KiB additional RSS per viewer, 17.80% CPU, and 12.85 ms p99. All four values were lower than for MediaMTX v1.23.0 at parallelism 1 and 2. All 4,528,000 expected RTP packets across the viewers arrived within the measurement window every time.
- **In [additional tests of packet timing within a frame](benchmarks/phase-4-pacing.md), myaku beat both settings on all 4 metrics in 5 of 9 conditions.** With 1,000 viewers and packets evenly spaced over 20 ms, myaku had lower p99 time to receive a complete frame. The first packet arrived sooner with MediaMTX. At 30 ms, all packets eventually arrived, but myaku delivered less than 99.9% of the expected bytes before the drain period in 4 of 5 trials. With [500 viewers](benchmarks/phase-4-pacing.md#where-did-the-result-reverse-at-500-viewers), both MediaMTX settings had lower RTP p99 for even spacing over 25 and 30 ms and for a 20 ms delay on the final packet alone.
- We implemented [frame batching and incremental receive buffer allocation](benchmarks/phase-4.md#effect-of-each-change). By default, the relay closes a viewer connection if its send queue cannot stay within 128 items, 128 KiB, and 250 ms.
- **Slow and stalled readers remain a limitation.** When 50 of 1,000 viewers slowed or stopped reading, the 950 normal viewers received all expected data. All 50 affected viewers disconnected on every default run. The experimental `--resync 1` option reduced disconnections to 0 in the main runs. Slow viewers received 40.61%, below the MediaMTX results of 42.53% and 42.91%.
- **A surviving connection does not guarantee video recovery.** In [decoding tests](benchmarks/phase-4.md#video-recovery) with `--resync 1`, all 250 stalled viewer sessions decoded fresh video when reads resumed at 20 seconds. At 20.5 seconds, sequence numbers jumped and 0 viewers decoded fresh video with FFmpeg 9.0.2 before observation ended. With the default disconnect policy, all 250 viewer sessions recovered after 1 reconnection at either timing.

The records include failed measurements, including the [initial send delay](benchmarks/phase-4-method.md#initial-runs-and-rerun) and an [interrupted decoding test](benchmarks/phase-4-method.md#why-we-reran-the-decoding-tests). Each main comparison ran for 20 seconds. The 2-hour Phase 5 test covered myaku alone.

## Earlier implementation and checks

- The [Phase 3 MVP](benchmarks/phase-3.md) relayed a stream from FFmpeg to multiple FFplay viewers. We verified that viewers joining or reconnecting could decode from a complete IDR frame. See the [original scope and limits](decisions/0006-mvp-scope.md).
- [Phase 2 measurements](benchmarks/phase-2.md) showed that MediaMTX queue depth and parallelism affected latency and the fraction of data slow viewers received. We then set the [numerical targets and stretch goal](decisions/0007-performance-targets.md).

## Approved initial design

After [Phase 1 research](research/index.md), we limited the [initial use of Blood 0.0.26](decisions/0001-use-blood.md) to experiments on a trusted Mac mini. We started with [one process](decisions/0002-process-model.md), [one event loop](decisions/0003-concurrency-model.md), and [bounded shared buffers and send queues](decisions/0004-buffer-management.md). The plaintext relay on the target Mac requires [no runtime dependencies outside the OS](decisions/0005-dependencies.md). The [Mac distribution uses one executable](decisions/0010-oss-distribution.md). Missing tools left some [Linux build questions](research/distribution.md) open at that stage.

[Roadmap](roadmap.md) · [Development guide](development.md)
