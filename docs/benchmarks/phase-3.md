# Phase 3 verification of RTSP/TCP relay behavior

[Run the tests](../development.md#check-real-clients-and-the-load-generator-on-a-mac-mini) · [Implementation](../../server/) · [How the relay works](../relay.md) · [Functional acceptance criteria](../decisions/0006-mvp-scope.md)

In this report, myaku refers to [Hakudo before the rename](../decisions/0011-hakudo.md#historical-test-records).

**All 452,800 packets arrived with 100 normal viewers. Each of 2 FFplay clients decoded 180 frames that matched direct decoding.** When 5 viewers slowed or stopped their reads, the other 95 viewers missed 0 packets. All 5 restricted viewers disconnected in both cases. Their delivery rate is the next issue to address.

## What we tested

We ran the tests on 2026-12-30 JST on a Mac mini with an M4 Pro, 14 cores, 64 GiB of memory, and macOS 27.3.1 arm64. For live streaming and load tests, we extracted `bf55b20` with `git archive` and used the release build produced by `./scripts/check`. We used Blood 0.0.26, Python 3.14.6, Go 1.27.4, and FFmpeg and FFplay 9.0.2. The [load test summary](phase-3/load.json) records the input and executable hashes.

We tested 1 condition at a time on `127.0.0.1` on the same Mac. We checked decoding with real clients, packet contents, and behavior at configured limits separately. We ran each load test condition once and drew no conclusions about performance differences between servers.

## Normal streams and the effects of slow and stopped reads

We used the [Phase 2 video and procedure](phase-2-method.md#input-and-measurement-window). The H.264 video ran at 720p, 30 fps, and 2 Mbit/s with a GOP of 60, no B-frames, and `-pkt_size 1200`. The 24-second stream contained 720 frames and 5,485 RTP packets. After a 4-second warm-up, the publisher sent 4,528 packets over 20 seconds, totaling 5,091,333 B per viewer. Viewers continued receiving for a final 2 seconds.

The [same Go program](../../experiments/phase2/) compared the data each viewer received with the input. It verified the negotiated SSRC and required all other RTP bytes to match the input. For each viewer, we divided the count of packets that arrived within 1/30 second after transmission began by the expected count, including missing packets. The table shows the lowest such rate. See [load.json](phase-3/load.json) for all conditions.

| myaku condition | Normal viewers | Received / expected | Most missed by 1 viewer | Lowest on-time rate |
| --- | ---: | ---: | ---: | ---: |
| 1 normal viewer | 1 | 4,528 / 4,528 | 0 | 100% |
| 10 normal viewers | 10 | 45,280 / 45,280 | 0 | 100% |
| 100 normal viewers | 100 | 452,800 / 452,800 | 0 | 100% |
| 1 joins midstream | 99 | 448,272 / 448,272 | 0 | 100% |
| 1 planned reconnect | 99 | 448,272 / 448,272 | 0 | 100% |
| 5 slow readers | 95 | 430,160 / 430,160 | 0 | 100% |
| 5 stop reading | 95 | 430,160 / 430,160 | 0 | 100% |

In all conditions, normal viewers recorded 0 duplicates, out-of-order packets, unexpected disconnects, and arrivals after measurement. Server logs showed that the server sent each normal viewer all 5,485 RTP packets over the full stream and finished with 0 queued entries.

### The 5 viewers with restricted reads

For about 16 seconds after receiving the last warm-up frame, slow viewers waited between reads to simulate 32 KiB/s. Stopped viewers did not read at all. Both groups then resumed normal reads. We disabled automatic reconnection and kept packets scheduled after a disconnect in the denominator.

| Condition | Received / expected for 5 viewers | Delivery rate | Missing | Most missed by 1 viewer | Lowest on-time rate | Viewer disconnects |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Slow | 3,563 / 22,640 | 15.74% | 19,077 | 3,817 | 0.022% | 5 |
| Stopped | 2,638 / 22,640 | 11.65% | 20,002 | 4,047 | 0% | 5 |

In both conditions, the server logged 5 `queue_timeout` events. It closed each connection when the oldest queued entry reached 250 ms. The viewer disconnects describe the same connections from the receiving end, so we keep the counts separate. Stopped viewers still received some packets because we counted data left in OS and other buffers when reads resumed.

## Joining midstream and planned reconnections

A single viewer joined 7.25 seconds into the stream. In the reconnect case, the same viewer had watched from the start until about 6 seconds and then disconnected. We excluded 737 packets sent before the viewer joined or 293 sent during the planned absence. We also checked for missing packets before reconnection.

| Server and action | Received / expected | Missing while waiting for IDR | Time to first RTP | Time to complete IDR | Received / expected starting with that IDR |
| --- | ---: | ---: | ---: | ---: | ---: |
| myaku, join midstream | 3,625 / 3,791 | 166 | 762.88 ms | 763.00 ms | 3,625 / 3,625 |
| MediaMTX, join midstream | 3,791 / 3,791 | 0 | 17.03 ms | 755.17 ms | 3,625 / 3,625 |
| myaku, reconnect | 4,069 / 4,235 | 166 | 764.66 ms | 764.77 ms | 3,625 / 3,625 |
| MediaMTX, reconnect | 4,235 / 4,235 | 0 | 20.63 ms | 757.61 ms | 3,625 / 3,625 |

Timing starts when the viewer receives the `PLAY` response. myaku starts sending at the next complete IDR, so it skips the preceding 166 packets. Earlier arrival of the first RTP packet does not guarantee that the viewer can decode video then. The [reporting code](../../experiments/phase2/reader.go) counts from the start of the first complete input IDR whose transmission began after the response. If a viewer misses that IDR, the missing count includes it.

### Differences in test conditions

- The load generator used `GOMAXPROCS=14`. We used the official MediaMTX v1.23.0 with `GOMAXPROCS=2`, `writeQueueSize=64`, and `writeTimeout=10s`. myaku used its [defaults](../relay.md#connection-lifetime-and-budgets). We tested paced decoding, joining midstream, and planned reconnection on MediaMTX as a control to verify that both servers could use the same receive code.
- For both servers, we checked the first 60 frames with paced input and concurrent reception. myaku delivered 495 packets. MediaMTX delivered 494, omitting the initial SEI. Both matched the checksum sequence of the 60 directly decoded frames. Each normal MediaMTX viewer missed 1 packet during warm-up. We recorded this difference separately from packets missed after warm-up.
- The load generator neither replays publisher SRs nor sends viewer RRs. myaku sends an SR and SDES to viewers every 10 seconds. [MediaMTX sends an SR](../research/mediamtx.md) at the first eligible packet and every 10 seconds thereafter. For 1 viewer watching the full stream, myaku delivered 2 RTCP blocks and MediaMTX delivered 3. These conditions differ from streaming with real clients.

## Could FFplay decode the video?

In the [normal midstream join test](phase-3/playback.json), we started 2 FFplay clients while FFmpeg sent 240 frames in real time. Both clients decoded 180 frames from IDR number 2 through the end. Their `showinfo` checksum sequences matched direct decoding. The first checksums appeared 2.287 and 2.288 seconds after launch. These times include FFplay startup and probing.

In the [decoding test after disconnection](phase-3/recovery.json), we used 1 stream for connections with a planned departure, slow reads, and stopped reads. The initial connections used a test RTSP client with a requested receive buffer of 4,096 B. Each client changed behavior after receiving 1 frame. After observing the server's disconnect log, we waited 100 ms and reconnected once with FFplay. We compared output from the next IDR after reconnection through the end against direct decoding.

| Condition | Successes / trials | Frames decoded in 1 trial | Time from observing the disconnect log to first decode |
| --- | ---: | ---: | ---: |
| Planned departure | 3 / 3 | 120 | 2.934 to 2.938 s |
| Disconnect after slow reads | 3 / 3 | 60 | 1.882 to 1.888 s |
| Disconnect after stopped reads | 3 / 3 | 60 | 2.885 to 2.892 s |

FFplay decoded the video on the first reconnect attempt in all 9 trials. Disconnect timing and time remaining until the next IDR varied by condition. We did not measure how long clients took to detect a disconnect, time to display, or the effects of repeated retries.

We separately tested the [75-second example in the development guide](../development.md#publish-and-watch-a-stream). We let the system select the listening port and ran 2 FFplay clients with `-nostats -vf showinfo` and dummy output. Both started within the first GOP after FFmpeg reported progress. Of 2,250 input frames, the 2 clients matched the checksum sequence for all 2,190 frames starting at IDR number 2. Viewing continued past the default 60-second session timeout and ended with the publisher's `TEARDOWN`. The server sent 7 RTCP blocks to the publisher and 7 to each viewer.

## Error handling and resource release

We ran 43 [Blood tests](../../server/) and 23 [TCP integration tests](../../experiments/phase3/test_relay.py). All 43 unit tests also passed in release mode with `--guard`, `--guard=underflow`, `--asan`, and `--ubsan` enabled separately. All 23 TCP integration tests also passed with a test binary built with `--asan`.

| Test | Result |
| --- | --- |
| Control traffic and connection changes | The relay distinguished requests arriving 1 byte at a time, concatenated requests, media arriving with a response, different channels, and competing publishers. After publishing restarted, it rejected the old Session, returned the new SDP, and waited until the next IDR to send |
| Video and reports | We checked sequence number and timestamp wraparound, duplicates, late and missing packets, and truncated FU-A fragments. The relay detected SPS/PPS changes even during corruption. A viewer's BYE closed only that connection |
| Write queue | We stopped reading until the queue reached each limit on count, bytes, and age, and verified the corresponding disconnect reason. The queue counted 1 partially written entry. The relay detected timeouts even without new input |
| Reservations and exhaustion | With a connection limit of 3, the budget accounted for the actual capacity of 4 slots allocated by Blood. The relay rejected new connections that would consume all remaining streaming capacity. When the first input exhausted capacity, the relay closed connections still in setup and processed the same RTP packet only once |
| Logs | We opened and closed 500 connections without reading the standard output pipe. Some logs went missing, but the viewer received all 50 frames sent and we could stop the server |
| Shutdown | In the same process, we connected 1 publisher and 2 viewers 64 times, ending each stream with an incomplete fragment. The file descriptor count returned to its startup value each time. We started and stopped the server on the same port 6 times, alternating SIGINT and SIGTERM |

In [all 7 myaku tests](phase-3/load.json), the file descriptor count was 6 before viewers connected and after the stream ended. With 100 viewers, the highest sample was 107. Peak use of the application's memory budgets was 5,345,572 B overall and 1,216,804 B for streaming. These figures [differ from RSS and OS socket memory](../relay.md#connection-lifetime-and-budgets). At shutdown, the counts of open connections, shared references, payloads, queued entries, reservations, and lost log entries were all 0.

For the standard release build, `otool -L myaku` listed only `/usr/lib/libSystem.B.dylib`. We started the server in an environment containing only `PATH=/usr/bin:/bin` and relayed a stream. Phase 5 will address the remaining [dependency and distribution check](../decisions/0005-dependencies.md) on a separate Mac without developer tools.

## Next decisions

In [Phase 4](../phases/04-optimization.md), we will alternate trials of myaku and MediaMTX at parallelism 1 and 2 over the same period. For slow and stopped reads, we will test the current disconnect policy and [keeping the connection open, dropping unsent frames, and resuming at the next complete IDR](../phases/04-optimization.md#recovery-after-slow-or-stalled-reads). We will check delivery rates and disconnect counts against the [tolerances](../decisions/0007-performance-targets.md#slow-viewers-stalled-viewers-and-reconnects) and compare recovery times after normal reads resume.

The results with 100 viewers do not establish behavior with 1,000 viewers or long-term stability. The next comparison will assess the numerical targets for peak RSS, increase per connection, CPU usage, and p99 separately from the stretch goal of beating MediaMTX on all metrics at once.
