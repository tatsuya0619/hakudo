# ADR 0006. Limit the MVP to one video stream over RTSP/TCP

**Accepted on 2026-12-30 JST** · [Phase 2 results](../benchmarks/phase-2.md) · [Performance targets](0007-performance-targets.md)

[ADR 0018](0018-aac.md) adds one optional AAC track to each H.264 publication.

[ADR 0016](0016-multiple-streams.md) extends the single-stream MVP to multiple paths on one port. Each stream retains one video track.

[ADR 0015](0015-h264-compatibility.md) revisits the RTP limit, B-frames and dynamic payload types for Phase 6. The original comparison below still uses 1,200-byte packets, payload type 96 and no B-frames.

## Context

The [Phase 1 prototype](../research/index.md) showed that Blood could keep writing to other viewers when some connections stalled. Next, we need to verify playback with real clients and manage pending writes and connection lifetimes when clients slow down or errors occur. Phase 3 evaluates functionality and whether we can reproduce the comparison. Phase 4 evaluates performance against MediaMTX.

## Options

| Scope | Benefits | Costs |
| --- | --- | --- |
| Forward RTP only | We can test the fan-out code early. | We cannot verify playback startup, connection cleanup, or interoperability with FFmpeg and FFplay. |
| **RTSP 1.0 with TCP interleaving and one H.264 track** | We can use the same input and viewers as in the benchmarks. | We must document the supported SDP, transport, and video parameters. |
| Include UDP, multiple tracks, and other streaming formats | Users have more deployment options. | We need reordering, clock synchronization, conversion, and tests for each format. |

## Accepted scope

Keep the [approved operating conditions](0001-use-blood.md). Run on `127.0.0.1` on the Mac mini with plaintext connections, a single process, one event loop, and shared buffers. Verify that the server has [no runtime dependencies beyond the OS](0005-dependencies.md). Use FFmpeg, FFplay, Go, and Python for development and testing.

- **Publishing.** Accept H.264 video from one FFmpeg publisher on one path, `/live`, and deliver it to multiple FFplay instances without re-encoding. For the comparison, use `-pkt_size 1200`, a 90 kHz clock, `packetization-mode=1`, fixed SPS/PPS in the SDP, and no B-frames. Support single NAL units, STAP-A, and FU-A. Check the input against the [SDP we examined](../research/rtsp.md). Reject audio and unsupported formats before streaming starts.
- **Control.** Handle `OPTIONS`, `ANNOUNCE`, `DESCRIBE`, `SETUP`, `RECORD`, `PLAY`, `GET_PARAMETER`, and `TEARDOWN`. Distinguish requests split across reads, multiple requests in one read, and `$` blocks. Validate `CSeq`, Session, request order, and channel-to-media mappings per connection.
- **Forwarding.** Preserve the video data and use the channel negotiated for each connection. Choose an output SSRC for each new publishing session. Use it consistently in viewers' `SETUP` responses, RTP, and RTCP. Handle viewers who start before the first input arrives. Terminate RTCP on each connection and validate sender reports, receiver reports, and BYE. Never forward one viewer's reports to other viewers. Record whether reports are present and how often they arrive as part of the comparison conditions.
- **Late joins.** Send the `PLAY` response first. Start forwarding at the next complete IDR. If the first sequence number and timestamp are still unknown, omit `RTP-Info` to avoid guessing. Bound the wait for the next IDR. Record the first RTP packet, the first complete IDR, and the actual start of decoding separately.
- **Out of scope.** Exclude audio, multiple publishers, UDP, encryption, authentication, LAN access, recording, HLS, WebRTC, SRT, and compatibility with MediaMTX configuration. Also exclude RTP repacketization and specify the packet size in usage examples. Revisit support for FFmpeg's default packet size after the [interoperability tests](../benchmarks/phase-2-method.md).

## Observable acceptance criteria

| Condition | Expected result |
| --- | --- |
| Normal streaming | FFmpeg and multiple FFplay instances connect. The checksums of decoded frames match the known input in order. In steady state, normal viewers have 0 missing, duplicate, out-of-order, or misdirected packets and no unintended disconnects. |
| Split or combined requests | Message boundaries survive reads of 1 byte at a time, multiple requests in one read, and media immediately after a response. Every response has the `CSeq` and Session for its request. |
| Late joins and reconnects | Decoding begins at a complete IDR even for viewers who join in the middle of a GOP. The next stream never reuses the previous SDP, IDR, packets, or Session. Account separately for planned departures, time waiting for an IDR, and packets missing after playback resumes. |
| Slow or stalled viewers | Writes cannot remain pending beyond the limits. Other viewers continue receiving data. Record bytes received, missing packets, and disconnect reasons for slow viewers. Test client reconnection after a disconnect separately. |
| Publisher exit or second publisher | Reject a second publisher even while the first still holds only a reservation. Close the stream's viewer connections on publisher exit, BYE, EOF, or idle timeout. Release reservations and queued references so another publisher can reuse the path. |
| Sequence number wraparound and loss | Packets survive wraparound of both the 16-bit sequence number and the 32-bit timestamp. Count duplicate, out-of-order, and damaged fragments. After loss, resume at the next complete IDR. |
| Invalid requests or resource exhaustion | Verify [expected response codes](../research/rtsp.md) and disconnect conditions. Test just below, at, and above each limit. An error on one connection must leave others running. |
| Cleanup and shutdown | After repeated shutdowns, active connections, queued items, and reference counts return to baseline. The file descriptor count does not grow indefinitely. The same port is reusable after shutdown. |

In Phase 3, automate tests of state transitions and boundary values. Verify exchanges with real clients and run load tests with a few viewers and with 100 viewers. Leave the performance verdict at 1,000 viewers to [Phase 4](../phases/04-optimization.md). For verification, record each stream's ID and bytes sent and received. Track peak queue length, peak queued bytes, and maximum queue age. Record the reasons for rejection, disconnection, and cleanup.

### Compatibility with the benchmark tools

Use the same [Go load generator](../../experiments/phase2/main.go) in Phase 3. The [startup and log checks](../../experiments/phase2/run.py) are specific to MediaMTX, so provide separate ones for Hakudo. Use identical inputs and receiver checks for both servers.

- Use `/live/streamid=0` for publishing, `/live/trackID=0` for viewing, channels `0-1`, and video payload type 96. Rewrite the SSRC once before sharing the packet. Preserve all other bytes, including the input sequence number, timestamp, marker, and payload. Do not reconstruct packets used in the comparison.
- The [current receiver](../../experiments/phase2/reader.go) counts all input after the `PLAY` response as expected. If a server intentionally skips packets before an IDR, they count as missing. Keep this count for both servers. Also count missing packets starting at the **first packet of the first complete input IDR after the response**. Starting at the first IDR received would hide loss of that IDR itself.
- The [Phase 2 decoding check](../../experiments/phase2/stream.go) writes the first 60 frames in a single burst before reading. This input is about 0.55 MB and may exceed the queue limits below. For Phase 3, verify decoding on both servers with paced writes and concurrent reads. Test the limits under burst traffic separately.
- The Phase 2 reconnect test covers planned departures. Test reconnection after the relay disconnects a slow viewer separately. Check the number of attempts and the time until decoding resumes.

## Initial limits for testing

[ADR 0009](0009-connection-limits.md) kept the default of 1,024 connections and made higher limits configurable.

Use provisional values for each limit in [ADR 0004](0004-buffer-management.md). These values carry no guarantees outside the measured conditions. Make the limits configurable and verify how connections and streams end when they cannot stay within them.

| Scope | Initial value | Rationale and when to revisit |
| --- | --- | --- |
| Send queue `N / B / T` | 128 items, 128 KiB, 250 ms | The [paced input](../benchmarks/phase-2.json) peaked at 88 items and 101,199 B in a 250 ms window. Allow headroom on each limit and include the one write in progress. Disconnect the affected viewer when a limit is exceeded. |
| IDR wait | 128 KiB for 1 frame, 3 seconds | The largest frame including interleaved headers was 30,798 B. The GOP lasts 2 seconds. Share the same frame across viewers. Start the timer at the first input after `PLAY`. Tests wait for all viewers to connect before publishing, so use the publisher idle timeout until the first input. |
| Stream `S` and process `G` | 32 MiB and 64 MiB | Start implementation tests at these values. At 128 slots each, 1,000 viewers need 128,000 slots. Calculate actual slot sizes, retained payloads, control reservations, and headroom for cleanup before adopting the limits. Monitor RSS and OS socket buffers separately. |
| Connections `C` | 1,024 | Allow room for setup and handover in addition to 1 publisher and 1,000 viewers. Reject connections below the limit if file descriptors or memory run short. |
| Control and input | 16 KiB for all headers, 64 KiB for SDP, 1,452 B for RTP, 4 KiB for RTCP | Compare these [candidate limits](../research/rtsp.md) with the 314 B SDP, maximum input RTP of 1,200 B, and maximum captured RTCP of 28 B. Check lengths before allocating and report an explicit error for unsupported input. |
| Timeouts | 5 seconds to receive a request, 10 seconds of publisher inactivity, 60 seconds for viewer sessions | Track separate deadlines for control request completion, video arrival, viewer liveness, and pending writes. Check deadlines even when there is no traffic. |

Closing connections early limits retained memory but increases reconnects and time spent waiting for the next IDR. If delivery or disconnects get substantially worse, compare [dropping unsent frames and resuming](0004-buffer-management.md). If a single core saturates first, revisit the [criteria in ADR 0003](0003-concurrency-model.md).
