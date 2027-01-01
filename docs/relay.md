# How Hakudo relays video

[Start and watch a stream](development.md#publish-and-watch-a-stream) · [Recovery](recovery.md) · [Scope decision](decisions/0006-mvp-scope.md) · [Functional checks](benchmarks/phase-3.md) · [Performance comparison](benchmarks/phase-4.md)

Hakudo forwards H.264 video from 1 FFmpeg publisher on `/live` to multiple viewers on the same machine. It binds to IPv4 loopback. It does not support audio, other paths, authentication, encryption, recording, or UDP.

To relay two independent streams on one machine, start a separate process for each. For example, run `./server/hakudo --port 8554` and `./server/hakudo --port 8555` in separate terminals. Use `/live` on the matching port for each publisher and its viewers. Each process has its own connection limit and memory budget.

## Publishing and viewing

| Stage | Publisher | Viewer |
| --- | --- | --- |
| Prepare | The relay checks the SDP on `ANNOUNCE` and reserves the path. A second publisher gets `455`. | Once publishing starts, `DESCRIBE` returns the viewer SDP. Before that, it returns `404`. |
| Connect | Send `SETUP /live/streamid=0` with `mode=record`. | Receive the output SSRC in the response to `SETUP /live/trackID=0`. |
| Start | `RECORD` makes the stream available. | The relay responds to `PLAY` and starts sending at the next complete IDR frame. It omits `RTP-Info` because the sequence number and timestamp are still unknown. |
| Continue | RTP refreshes the publisher's inactivity deadline. | `OPTIONS`, an empty `GET_PARAMETER`, and RTCP keep the session alive. |
| End | `TEARDOWN`, BYE, EOF, an error, or a timeout ends the stream and closes all viewers in that generation. | A viewer leaving closes only its own connection. Reconnecting requires a new Session. |

The [receive path](../server/framing.blood) separates RTSP headers, the body of the size given by `Content-Length`, and interleaved blocks that start with `$`. The relay parses the [request](../server/rtsp.blood) and [transport](../server/transport.blood). At each [state transition](../server/control.blood), it checks that CSeq increases and validates the Session, request order, and path. Each connection negotiates `RTP/AVP/TCP;unicast` and adjacent RTP and RTCP channels. Publisher and viewer channel numbers can differ.

The relay returns `400` for malformed requests, `415` for unsupported SDP, `454` for a Session mismatch, and `455` for an invalid state. It returns `461` for unsupported transport, `501` for an unsupported method, and `505` for a version mismatch. It echoes CSeq if it can parse a unique value, then closes the connection after an error response. Unnegotiated channels, oversized blocks, and invalid RTP or RTCP also close the affected connection.

## Input diagnostics

If FFmpeg reports 415 during `ANNOUNCE`, look for `event=closed` and `status=415` in the [server log](../server/events.blood). Read the `reason` field. The `port` on this line belongs to the client. An unsupported offer receives an empty response body. The rejected connection does not reserve the path or interrupt an existing publication.

| Reason | What to check |
| --- | --- |
| `unsupported_audio` | The publisher announced audio, alone or alongside video. Use `-an` on the publisher. |
| `unsupported_codec` | The video encoding is outside the H.264 subset, for example H.265. Use `-c:v libx264`. |
| `unsupported_tracks` | Send one video track. With an input file, select the first video with `-map 0:v:0 -an`. |
| `unsupported_payload_type` | Choose one dynamic RTP payload type from 96 through 127. |
| `invalid_sdp` | Check the [supported SDP](#why-the-relay-waits-for-a-complete-frame), including matching numbers, clock rate, parameter sets and control URL. |
| `unsupported_content_type` | Set `Content-Type` to `application/sdp`. |

The following publisher errors after `RECORD` close the publication and its viewers. Correct the input before publishing again. An invalid RTCP block from a viewer closes only that viewer. For ordinary fragment loss the relay [waits for another IDR](#why-the-relay-waits-for-a-complete-frame).

- `payload_type_mismatch` means the RTP payload type differs from the one in ANNOUNCE. The marker bit is separate.
- `rtp_too_large` or `rtcp_too_large` means the declared packet exceeds its [input limit](#connection-lifetime-and-budgets). Check `--rtp-bytes` or `--rtcp-bytes`. To reduce the RTP size on FFmpeg, try `-pkt_size 1200`. A zero-length block still reports `block_length`.
- `frame_bytes` means a complete picture would exceed the frame budget, even if each packet fits. Reducing packet size alone adds headers. Check the encoder's peak frame size and the queue budget.

## Why the relay waits for a complete frame

The [SDP parser](../server/sdp.blood) follows the [FFmpeg example](research/rtsp.md). It requires one H.264 video track, a 90 kHz clock, `packetization-mode=1`, and fixed SPS and PPS values. It checks Base64, NAL types, matching IDs, minimum field lengths, and the profile if given. We also consulted [FFmpeg's SPS and PPS syntax](https://github.com/FFmpeg/FFmpeg/blob/master/libavcodec/cbs_h264_syntax_template.c). The relay does not decode the video to validate the full bitstream. Use one [dynamic payload type](decisions/0015-h264-compatibility.md) from 96 to 127, written in decimal without leading zeros. The `m=video`, `a=rtpmap` and `a=fmtp` lines must agree. DESCRIBE preserves this number. The encoding and format parameter names are case-insensitive.

1. The [RTP parser](../server/rtp.blood) reads the sequence number, timestamp, SSRC, marker, and payload. The [H.264 parser](../server/h264.blood) checks single NAL units, STAP-A packets, and FU-A fragments. Sequence numbers and timestamps can wrap. The relay uses sequence numbers to count and discard duplicate and late packets. With B-frames, a later packet can have an earlier presentation timestamp. The relay forwards pictures in decoding order and keeps their timestamps.
2. The [stream state](../server/stream.blood) holds packets with the same timestamp until the marker arrives. If a fragment is missing, viewers never receive just the beginning of the frame. A new viewer cannot join a frame in progress. After loss or fragment damage, the relay waits for the next complete IDR frame. A change in SPS or PPS ends the stream. So does loss that prevents the relay from verifying a fragmented SPS or PPS against the current settings.
3. The [send queue](../server/queue.blood) shares each packet body as `Shared<Bytes>`. The relay writes the SSRC chosen for this stream generation into the body once, leaving all other RTP bytes intact. It adds a `$` header per connection and advances by the number of bytes written. RTSP responses and RTCP follow the same ordering. A partial write must finish before another message can start.

When the queue is empty, the relay can batch a frame of 2 to 64 packets up to 64 KiB including headers. It assembles the frame in 1 scratch buffer for the first viewer and rewrites only the headers when channel numbers differ. Each viewer can receive the same video bytes in a single send. If the OS accepts only part of the frame, the relay resumes at that offset using individual blocks. For frames outside the batching limits, it passes headers and bodies separately from the start.

When a publisher spreads packets across a frame, the first RTP packet waits for the last. The [packet timing tests](benchmarks/phase-4-pacing.md) measured time to first packet and time to complete frame separately at the viewer.

The relay terminates [RTCP](../server/rtcp.blood) on each connection. By default, every 10 seconds it waits for the send queue to empty and sends a sender report (SR) to the viewer. If the publisher has sent an SR, the relay sends it a receiver report (RR). Both include SDES. Packet and octet counts cover data already sent. The SR clock advances at 90 kHz from the timestamp and completion time of the first RTP packet sent to that viewer. It does not follow later presentation time jumps or correct for source clock drift. The relay keeps each viewer's reports private to that connection.

## Connection lifetime and budgets

[Startup](../server/main.blood) sets up the listener and signal handling. The [event loop](../server/relay.blood) owns the connections and stream. The [connection handler](../server/peer.blood) waits for socket readiness and checks deadlines on every pass. Each notification carries a connection number that stays unique even when the OS reuses a file descriptor (FD).

A pass allows up to 16 accepts, 16 receive operations per connection, and 64 send operations per connection. After writing 64 KiB, the relay defers the next write to the next pass. It splits delivery at viewer boundaries, aiming for 1,024 items per batch. Delivery must finish before the next frame starts.

[Rationale for limits](decisions/0006-mvp-scope.md#initial-limits-for-testing) · [Connection and budget examples](development.md#set-connection-and-memory-limits) · [Settings](../server/limits.blood) · [Budget calculations](../server/budget.blood)

| Resource | Defaults and behavior at the limit |
| --- | --- |
| Input | Headers up to 16 KiB, SDP 64 KiB, RTP 1,472 B, and RTCP 4 KiB. Packet limits exclude the 4-byte interleaved header. Every frame, including a non-IDR frame, has a limit of 128 KiB including interleaved headers. |
| Time | 5 seconds for partial input, 10 seconds of publisher inactivity, and 60 seconds for a viewer session. The IDR wait lasts 3 seconds from the first input after `PLAY`. |
| Send queue | 128 items, 128 KiB, and 250 ms. A partially sent block counts at its full size. By default, the relay closes any connection that cannot stay within all limits. |
| Stream | 32 MiB for per-connection send slots and shared bodies. Admission keeps enough space for the largest frame seen so far. If input needs more space, the relay first releases viewers holding old RTP, then connections still in setup, retrying allocation. If that fails, the stream ends. |
| Total | 64 MiB including the stream budget and connection state array. If the relay cannot reserve receive buffers or send slots, it rejects the new connection. |
| Connections | The default of 1,024 includes the publisher, viewers, and connections in setup. Adjust it with `--max-connections`. The effective cap is the smaller of the requested value and the soft FD limit minus 16. |

On the tested arm64 build, startup reserves **3,110,608 B** when all 1,024 default slots are available. This covers 2 MiB for control and shutdown, 408 B × 1,024 for connection state, and 595,664 B for the stream. The stream portion includes 7,710 packet slots of 24 B each, 64 KiB for batching, 263,168 B for video settings and SDP, and 81,920 B for partial publisher input.

With the [connection limit](decisions/0009-connection-limits.md) set to 10,000, the same build reserves **6,772,816 B** at startup. The connection state array grows, and even unused slots count toward the budget. Accepting a connection also allocates 128 send slots of 48 B and an initial 2 KiB receive buffer. When a long request or other input requires a larger buffer, both old and new capacities count during replacement. Each shared body counts once at its capacity plus 40 B of overhead. The budget recovers that amount when the last reference goes away.

Blood 0.0.26 can allocate more slots than requested in `Vec.with_capacity`. At startup, the relay checks the capacity of an empty array of the same type. It enforces the configured count and charges actual capacity to the budget. This accounting covers application reservations and allocations. It excludes allocator padding, stacks, and OS socket buffers. We measure RSS separately.

## Experimental recovery for slow viewers

On macOS, run `./hakudo --resync 1` to try [dropping whole frames and resuming](../server/resync.blood). On Linux, `--resync 1` exits with code 2 before opening the listener. Both platforms default to disconnecting viewers that exceed the queue limits.

1. The relay estimates whether the next frame fits using the socket send buffer size `SO_SNDBUF` and unsent bytes `SO_NWRITE`. It subtracts writes from the last free space estimate and checks again before exceeding it. If space is short and no earlier item is pending, the frame waits in the existing queue for up to 250 ms by default. The relay checks every 10 ms while continuing to serve other connections.
2. If a frame cannot fit within the time, item, or byte limits, the relay drops frames it has not started writing on that connection and releases their references. It keeps a partially written frame through its final marker, even at an RTP boundary. It preserves the order of RTSP responses and RTCP. Bytes already passed to the OS cannot be recalled.
3. When the relay can resume, it starts at the next complete IDR frame. If an IDR arrives on the pass when a partial frame becomes writable, the relay first gives that write one pass to advance. Sequence numbers skip. Waiting for the next IDR and draining old video in OS buffers both delay the return to live video.
4. The deadline from the first drop to the end of the recovery IDR write is `--session-ms`, 60 seconds by default. Control requests can extend the normal session deadline only. The earlier deadline determines whether the reason is `resync_timeout` or `session_timeout`. The relay also disconnects on a timeout for a partial write or control response, or when one frame exceeds the queue limit.

Free space is an estimate. A write can still be partial when the estimate looks sufficient. If the estimate is unavailable or the OS has 0 unsent bytes, the relay makes as much progress as possible with normal nonblocking writes. Recovery is not guaranteed. After a large sequence number gap, FFmpeg may reject the first RTP packet and fail to resume video even when the relay sends a complete IDR. See the [tests that isolated the effect of sequence numbers](benchmarks/phase-4.md#large-jumps-in-sequence-numbers).

## Read the logs

The relay writes one [event](../server/events.blood) per line to stdout. The `token` field identifies a connection and `gen` identifies the publisher connection. In `ready`, `port` is the listen port. In `accepted` and `closed`, it is the client's source port. The relay omits Session values.

- In `closed`, check `reason` and `status` for the close reason and last RTSP response. The fields `peak_n`, `peak_bytes`, and `peak_ns` record the highest item count, byte count, and age of the oldest queued item. The `pending` field counts unsent items at close. The `tx` field counts bytes passed to the OS. Check the receiver for bytes actually delivered.
- The `skipped` count includes frames omitted for a slow viewer and non-IDR frames skipped during recovery. The `resumes` count records complete recovery IDR frames handed to the OS. [Recovery tests](benchmarks/phase-4.md#video-recovery) check actual decoding separately.
- In `source_end`, `missing` counts missing sequence numbers, `duplicate` counts duplicates, `late` counts packets behind the highest sequence number, `damaged` counts packets classified as damaged, and `incomplete` counts unfinished frames discarded while buffered. Late arrivals do not reduce `missing`.
- In `idle`, connections, references, bodies, and queued items drop to 0. The `bytes` and `stream` values return to their startup reservations. On SIGINT or SIGTERM the relay stops accepting connections and tries to finish writes for up to 250 ms. At `stopped` it releases fixed reservations as well. If `log_drops` is nonzero, the log cannot verify every event.
