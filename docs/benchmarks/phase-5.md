# Phase 5 stability and recovery

[Reproduction steps](phase-5-method.md) · [Test criteria](../decisions/0008-phase-5-scope.md) · [MediaMTX comparison](phase-5-comparison.md) · [Recovery guide](../recovery.md) · [Distribution decision](../release.md)

In this report, myaku refers to [Hakudo before the rename](../decisions/0011-hakudo.md#historical-test-records).

**All 4 tests met the [ADR 0008](../decisions/0008-phase-5-scope.md) criteria for steady streaming, viewer turnover, slow reads, and stalled reads.** During 2 hours of streaming to 1,000 normal viewers, p99 ranged from 13.130 to 13.358 ms across 5-minute windows. Median RSS was 12.34 MiB in both the first and last 15 minutes.

Every slow or stalled viewer disconnected in every round. Reconnecting restored live video but could not recover the missed footage. When everyone left, the server released connections and reservations. RSS stayed above its startup level.

Only myaku ran the 2-hour test. In a [separate comparison with MediaMTX using 20-second trials](phase-5-comparison.md), we evaluated the same executable's normal performance and delivery to slow and stalled readers separately. The [short comparison with 100 viewers on a MacBook Air](phase-5-macbook.md) checked whether the build and verification steps worked on a second Mac.

## Test scope

We ran the tests on a single Mac mini on 2026-12-31 JST (14-core Apple M4 Pro, macOS 27.3.1 arm64). We used Blood 0.0.26 to build a release executable after [removing the fixed connection limit](../decisions/0009-connection-limits.md). We kept the default disconnect policy, 1,024 connection slots, a 32 MiB stream budget, and a 64 MiB total budget. The test used RTSP/TCP on `127.0.0.1`, 1 publisher, and 1 path. The publisher wrote 1 whole frame at a time, using H.264 at 720p and 30 fps with a 2-second GOP.

We fixed the measurement code at revision `3421cf6` and ran each test once, in sequence. We saved the environment, input, build, log hashes, and summaries in [results.json](phase-5/results.json). Looping the 24-second clip produced about 2.054 Mbit/s of RTP per viewer. The 1,000 viewers received about 2.054 Gbit/s in aggregate over loopback. This test cannot establish physical network bandwidth or the maximum viewer count.

## Did latency and resident memory grow over 2 hours?

![RTP p99 and maximum latency in 5-minute windows for 1,000 viewers over 2 hours. Both stayed below 33.33 ms during measurement.](phase-5/latency.svg)

The first [5-minute window](phase-5/windows.csv) covers warm-up. The next 24 windows cover the measurement. We timed each RTP block from just before the publisher wrote its frame until a viewer finished reading the block. This excludes display time. We pooled the packets when computing p99 instead of averaging per-viewer percentiles.

| Measurement | Result |
| --- | ---: |
| Frames and RTP input | 216,000 frames, 1,645,500 packets |
| RTP packets received across all normal viewers | 1,645,500,000 / 1,645,500,000 |
| Missed deliveries, duplicates, reordering, unexpected disconnections, and send failures | All 0 |
| Median of the per-window p99 values | 13.288 ms |
| Slowest RTP packet | 25.242 ms |
| Change in median RSS between the first and last 15 minutes | 0 B (limit of 2 MiB growth) |
| Server CPU use (1 core = 100%) | 16.85–17.22% |
| CPU use of the Go process sending and receiving traffic | 84.44–88.20% |
| Host CPU use (all cores = 100%) | 12.81–13.80% |

During the 5-minute warm-up, 3,640 of 68,580,000 deliveries took longer than 1 frame period. The maximum was 36.060 ms. During measurement, 0 exceeded that threshold. Each viewer sent 375 RTCP RRs including warm-up. The server's receive count matched. The server maintained 1,001 connections and 1,007 file descriptors (FDs) until viewers began leaving as they received the last frame.

We compared medians from 9,000 RSS samples at the start and 9,001 at the end. Scheduling the last CPU sample about 20 ms before transmission ended added 1 sample to the last interval. Maximum send lag was 15.041 ms during measurement. The longest sampling interval was 109.72 ms. This single run cannot establish stability over several days or the spare capacity of individual load generator threads.

## Replacing 50 viewers every 10 seconds

For 30 minutes, 950 viewers kept reading. The other 50 closed their connections together and rejoined on new connections every 10 seconds. The `churn` entries in the [reconnection records](phase-5/rejoins.csv) cover 180 rounds.

| Group or metric | Result |
| --- | --- |
| 950 continuous viewers | All 390,806,250 packets arrived. Missed deliveries, duplicates, reordering, and disconnections were all 0. |
| p99 in each 5-minute window | 12.479–12.669 ms. In the first 5 minutes, 6,786 packets exceeded 1 frame period, or 0.00174% of the 30-minute total. Maximum 39.355 ms. |
| 50 rotating viewers | All 9,000 reconnections succeeded (50 viewers × 180 rounds). They received all 18,495,050 packets from the first IDR sent after the PLAY response to the next planned departure. |
| Decoding by 1 viewer per round | 180/180 matched the input. The time from starting reconnection to the first decode ranged from 1.062 to 1.254 seconds, with a median of 1.072 seconds. |

Turnover started at 5 seconds, consistently about 1 second before the next IDR. Other reconnection times may give different decoding delays.

## When 50 viewers slow down or stop reading

We connected 950 normal viewers and 50 viewers that slowed or stopped reading for 16 seconds. Each 5-minute test repeated the restriction 10 times at 30-second intervals starting at 5 seconds. We expected the send queue deadline to close the affected connections. The client waited 100 ms from the later of read resumption and confirmed disconnection, then reconnected once.

| Metric | Slow | Stalled |
| --- | ---: | ---: |
| Packets received by the 950 normal viewers | 65,151,000 / 65,151,000 | 65,151,000 / 65,151,000 |
| Missed deliveries, duplicates, reordering, disconnections, and send failures for normal viewers | All 0 | All 0 |
| Normal viewers' p99 / maximum | 12.809 / 36.975 ms | 12.587 / 33.798 ms |
| Normal viewers' RTP packets over 1 frame period | 4,212 (0.00646%) | 1,040 (0.00160%) |
| Average amount read by restricted viewers during the restriction | 31.08 KiB/s per viewer | 0 B |
| Eventual delivery rate for RTP sent during the restriction | 360,400 / 1,826,950 (19.73%) | 276,350 / 1,826,950 (15.13%) |
| Restricted viewers disconnected for `queue_timeout` | 500/500 | 500/500 |
| Successful reconnections | 500/500 | 500/500 |
| Packets received from the first IDR after reconnection | 1,429,100 / 1,429,100 | 1,429,100 / 1,429,100 |

**The delivery rate for stalled viewers exceeded 0%** because they could still read buffered data from the original TCP connection after resuming. This does not mean that video played during the 16-second pause. The [Phase 4 mixed workloads](phase-4.md) include time spent reading at normal speed in the denominator. The delivery rates are therefore not directly comparable.

### Time to fresh video

In the [decode records](phase-5/pictures.csv), we rotated 5 viewers per round and used FFmpeg to decode the first expected IDR after reconnection. We checked all 50 viewers once in each condition. Every frame matched the direct decode of the input.

| Interval | Slow median [minimum–maximum] | Stalled median [minimum–maximum] |
| --- | ---: | ---: |
| Start of reconnection to start of input IDR transmission | 0.922 [0.921–0.933] s | 0.919 [0.913–0.931] s |
| Start of reconnection to completed decode (3-second limit) | 0.996 [0.990–1.009] s | 0.991 [0.986–1.002] s |
| Start of read restriction to completed decode | 17.097 [17.092–17.110] s | 17.097 [17.093–17.104] s |

Waiting for the next IDR accounted for most of the time between starting reconnection and completing the decode. We did not measure the duration of a visible freeze or the time a player would take with its own retry policy.

## What returns to baseline when the load ends?

In all 4 tests, connection, reference, video payload, and queue counts fell to 0. FD count returned to 6, stream reservations to 595,664 B, and total reservations to 3,110,608 B. They held those values for the next 60 seconds. Recovery time in the table runs from the end of the load to the first sample that confirmed recovery of both FDs and reservations. Sampling about every 100 ms cannot resolve differences of a few milliseconds.

| Test | Connections under load | FDs under load | Recovery observed | Idle RSS at startup → 60 seconds after load |
| --- | ---: | ---: | ---: | ---: |
| Steady | 1,001 | 1,007 | 108 ms | 2.05 → 12.34 MiB |
| Churn | 951–1,001 | 957–1,007 | 106 ms | 2.05 → 12.41 MiB |
| Slow | 951–1,001 | 957–1,007 | 108 ms | 2.05 → 12.48 MiB |
| Stalled | 951–1,001 | 957–1,007 | 108 ms | 2.05 → 12.45 MiB |

The [5-minute records](phase-5/windows.csv) include the publisher in the counts under load. Stream reservations peaked at 6,818,400 B and total reservations at 11,383,392 B. The budgets limit the reservations the server tracks. They exclude process-wide RSS and OS socket buffers.

In each test, after the server returned to idle, a new publisher and viewer connected to the same process. The viewer received only the 19 IDR packets with new timestamps and sequence numbers. The server rejected the old Session with RTSP 454. Both stream and total reservations fell to 0 B at process shutdown.

### Does RSS keep growing across connection cycles?

Since RSS stayed elevated after steady streaming, we kept the same process running in a [separate repeated test](phase-5-method.md#repeat-the-rss-check-after-removing-load). In each of 10 cycles, a new publisher streamed to 1,000 viewers for 68 seconds and everyone disconnected. The viewers received a total of 155,570,000 RTP packets.

The [records for all 10 cycles](phase-5/reuse.json) show a startup RSS of 2.05 MiB. In all 10 cycles, RSS was 12.36 MiB (12,959,744 B) immediately after disconnection and 5 seconds later. Each time, the server had 6 FDs and reservations matched startup. We observed no growth in resident memory across cycles under these conditions. This test alone cannot explain the retained memory, predict behavior at higher loads, or rule out long-term leaks.

## Failure impact and recovery

We ran the [existing TCP tests](../../experiments/phase3/test_relay.py) and [new recovery tests](../../experiments/phase5/test_lifecycle.py) with the same release build. All 3 new tests also passed 10 consecutive runs. The [recovery guide](../recovery.md) covers default behavior and manual steps after a failure.

| Condition | Observed behavior |
| --- | --- |
| A limit of 3 connections with a publisher, a viewer, and 1 client in setup | The server rejected the next connection with `connection_limit`. The existing viewer received the next IDR. A stream in a separate process remained available. |
| Stream or process budget exhausted | The server rejected new connections with `memory_limit`. A configuration that could not cover fixed costs at startup exited before listening. |
| A viewer sent an invalid RTSP request, used an unnegotiated channel, or sent malformed RTCP | The server closed that connection and continued forwarding to other viewers on the same stream. |
| Publisher disconnected mid-frame | The server recorded `incomplete=1` and closed viewing and setup connections. A separate process kept streaming. We verified the SDP and first IDR of a new stream. |
| Publisher went silent, sent invalid RTP or RTCP, or reset the connection | The stream ended and its viewers disconnected. The publisher must reconnect, then viewers must rejoin with new Sessions. |
| SIGKILL terminated the test relay midstream | The publisher and viewer disconnected. We restarted on the same port. The server rejected the previous Session with 454 and delivered video starting at the first new IDR. |

The default listener binds to IPv4 `127.0.0.1`. Other processes on the same Mac can use it without authentication. We checked [request and input limits](../relay.md#connection-lifetime-and-budgets). Logs omitted the test Session, SDP title, User-Agent values from accepted and rejected requests, and markers in RTP payloads. They still recorded ports, connection numbers, close reasons, and byte counts. The checks excluded other applications' logs and raw test data.

### Parser tests

The [generated tests in Blood 0.0.26](../../server/roundtrip_tests.blood) combined fields within supported formats. They checked RTSP CSeq, Session, and channels, RTP sequence numbers and timestamps, the RTCP sender and middle 32 bits of the NTP timestamp, and H.264 parameters after replacing the publisher information in SDP. With `--fuzz 512` on the VM, all 512 cases in each of 4 groups passed, totaling 2,048 cases. These tests do not cover every byte sequence or network state transition. See [how to rerun them](../development.md#check-stability-and-recovery).

## Playback with real clients

On the Mac mini we used the [executable rebuilt in a separate directory](../release.md#rebuild-from-source) and repeated the [Phase 3 procedure](../development.md#check-real-clients-and-the-load-generator-on-a-mac-mini). Both [FFplay viewers joining midstream](phase-5/regression/playback.json) matched the direct decode for 180 frames each. Both reached the first decode about 2.27 seconds after startup. This test used SDL dummy output. The developer separately [checked visible playback on a MacBook Air](../release.md#playback-on-a-macbook-air).

In the [reconnection test](phase-5/regression/recovery.json), we waited 100 ms after detecting the server's disconnection log and started a new FFplay process. All 9 cases recovered in 1 connection attempt and matched the remaining video.

| Original viewer state | Confirmed disconnect to first decode (range across 3 trials) | Frames decoded after reconnecting |
| --- | ---: | ---: |
| Planned departure | 2.934–2.945 s | 120 each |
| Slow | 1.893–1.901 s | 60 each |
| Stalled | 2.924–2.930 s | 60 each |

This test detects a disconnection on the server for a viewer with a small receive buffer and starts a separate player. The start time relative to the next IDR differs from the 1,000-viewer test above. Treat these decoding times separately.

In [load tests with up to 100 viewers](phase-5/regression/load.json), normal streaming delivered every packet in every run. For 100 viewers, that meant 452,800 packets. When 5 viewers slowed or stalled, those 5 disconnected in both conditions. The other 95 received 4,528 packets each, totaling 430,160.

For 1 viewer joining midstream or reconnecting as planned, myaku withheld 166 packets while waiting for the next IDR and missed 0 deliveries after it. MediaMTX forwarded the packets during the wait as well. The first 60 frames also showed the [same difference as Phase 3](phase-3.md). For 495 input packets, myaku forwarded 495 and MediaMTX forwarded 494. Both decoded outputs matched the input.
