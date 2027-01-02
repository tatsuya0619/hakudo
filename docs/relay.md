# How Hakudo relays video and audio

[Start and watch a stream](development.md#publish-and-watch-a-stream) · [Recovery](recovery.md) · [Scope decision](decisions/0006-mvp-scope.md) · [Functional checks](benchmarks/phase-3.md) · [Performance comparison](benchmarks/phase-4.md)

Hakudo relays multiple live streams on one IPv4 listener. Each path has one source and can have many viewers. A source can push to the listener or [let Hakudo pull from it](rtsp-pull.md). It sends [H.264 or H.265](#video-formats) and can add one [AAC track](#aac-audio). The default is plaintext RTSP over TCP on `127.0.0.1`. In [protected mode](protected-access.md), the relay requires mutual TLS for RTSP, RTP and RTCP on the chosen IP. The server does not record media or support UDP.

## Stream names

Use the same URL to publish and watch, for example `rtsp://127.0.0.1:8554/live`. A second publisher can use [`/floor/camera-2` on the same port](../README.md#add-a-second-stream). In protected mode, use `rtsps://` with the exact listen IP and port. Configure each path in the grants file. In default mode a publisher can choose any valid, unreserved path.

A row in `--pulls` reserves its local path until shutdown. An authorized `ANNOUNCE` for that path receives `455` even between attempts. A viewer can join after the upstream accepts `PLAY`. Before that it receives `404`. The protected listener checks grants first and returns `403` for a missing permission.

- After the initial slash, use 1 to 128 ASCII characters including internal slashes. Each segment may contain letters, digits, `.`, `_` and `-`. Empty segments, `.` and `..` as whole segments, percent escapes, fragments and query strings are invalid.
- Names are case-sensitive. One trailing slash on the stream URL is optional. `/live`, `/Live` and `/live/main` identify three different streams. The suffixes `/streamid=0` and `/streamid=1` select publisher tracks during `SETUP`. Viewers use `/trackID=0` for video and `/trackID=1` for audio.
- A successful `ANNOUNCE` or `DESCRIBE` binds that connection to one [path and publication](decisions/0016-multiple-streams.md). To switch streams, open another connection. When a publisher leaves, old viewers can finish queued data. They must reconnect to see a replacement, even on the same path.

## Publishing and viewing

| Stage | Publisher | Viewer |
| --- | --- | --- |
| Prepare | The relay checks the SDP on `ANNOUNCE` and reserves the path. A second publisher on that path gets `455`. | Once publishing starts, `DESCRIBE` returns the viewer SDP. Before that, it returns `404`. |
| Connect | Send `SETUP` with `mode=record` for every announced track. The first media section uses `streamid=0`, even when it carries audio. | Send `SETUP` for either or both tracks in any order. Each response identifies the output SSRC for that track. |
| Start | `RECORD` makes the stream available. | After `PLAY`, video viewers wait for the next complete keyframe. Audio-only viewers start at the next complete audio group. The relay omits `RTP-Info` because the next packet is unknown. |
| Continue | RTP on either track refreshes the publisher's inactivity deadline. | `OPTIONS`, an empty `GET_PARAMETER`, and RTCP keep the session alive. |
| End | `TEARDOWN`, BYE, EOF, an error, or a timeout ends the stream and closes all viewers in that generation. | A viewer leaving closes only its own connection. Reconnecting requires a new Session. |

In protected mode every incoming client must complete the TLS handshake before sending RTSP. Use the full URL in each request, including track requests such as `SETUP rtsps://127.0.0.1:8554/live/trackID=0 RTSP/1.0`. The exception is `OPTIONS *`. A verified client can use `OPTIONS` without a path grant. For stream requests, the relay checks the [client certificate, role and exact path](../server/access.blood) before looking up the publisher or binding a session. A denied request returns `403` with no SDP or Session header, whether the path is free, occupied or absent. Checks continue on the bound connection. The responses below assume access is allowed.

The [receive path](../server/framing.blood) separates RTSP headers, the body of the size given by `Content-Length`, and interleaved blocks that start with `$`. The relay parses the [request](../server/rtsp.blood) and [transport](../server/transport.blood). At each [state transition](../server/control.blood), it checks that CSeq increases and validates the Session, request order, and path. Each track negotiates `RTP/AVP/TCP;unicast` and adjacent RTP and RTCP channels. Use separate channel pairs on one connection. The second `SETUP` needs the Session returned by the first. A repeated track returns `455`. Overlapping channels return `461`. Publisher and viewer channel numbers can differ.

The relay returns `400` for malformed requests, `404` for invalid or mismatched paths, `415` for unsupported SDP, `454` for a Session mismatch, and `455` for an invalid state. It returns `461` for unsupported transport, `501` for an unsupported method, `503` when path admission fails, and `505` for a version mismatch. It echoes CSeq if it can parse a unique value, then closes the connection after an error response. Unnegotiated channels, oversized blocks, and invalid RTP or RTCP also close the affected connection.

## Input diagnostics

If FFmpeg reports 415 during `ANNOUNCE`, look for `event=closed` and `status=415` in the [server log](../server/events.blood). Read the `reason` field. The `port` on this line belongs to the client. An unsupported offer receives an empty response body. The rejected connection does not reserve the path or interrupt an existing publication.

| Reason | What to check |
| --- | --- |
| `unsupported_audio` | Check the [AAC settings](#aac-audio). Send H.264 or H.265 with one supported AAC track or use `-an` for video alone. |
| `unsupported_codec` | The video encoding is unsupported, for example VP9. Try `-c:v libx264` or `-c:v libx265`. |
| `unsupported_tracks` | Send one video track and at most one audio track. A file can contain extra tracks. Choose them with `-map 0:v:0 -map 0:a:0`. |
| `unsupported_payload_type` | Use a different dynamic RTP payload type from 96 through 127 for each track. |
| `invalid_sdp` | Check the [supported SDP](#video-formats), including matching numbers, clock rate, parameter sets and control URL. |
| `unsupported_content_type` | Set `Content-Type` to `application/sdp`. |

The following publisher errors after `RECORD` close the publication and its viewers. Correct the input before publishing again. An invalid RTCP block from a viewer closes only that viewer. For ordinary fragment loss the relay [waits for another keyframe](#why-the-relay-waits-for-a-complete-frame).

- `payload_type_mismatch` means the RTP payload type differs from the one in ANNOUNCE. The marker bit is separate.
- `rtp_too_large` or `rtcp_too_large` means the declared packet exceeds its [input limit](#connection-lifetime-and-budgets). Check `--rtp-bytes` or `--rtcp-bytes`. To reduce the RTP size on FFmpeg, try `-pkt_size 1200`. A zero-length block still reports `block_length`.
- `invalid_rtp` can indicate a changed SSRC or parameter set, an unreadable aggregate or an unsupported packet type such as H.265 PACI.
- `frame_bytes` means a complete picture would exceed the frame budget, even if each packet fits. Reducing packet size alone adds headers. Check the encoder's peak frame size and the queue budget.

## Video formats

The [session description](../server/sdp.blood) must specify one video track with a 90 kHz clock and a [dynamic payload type](decisions/0015-h264-compatibility.md) from 96 to 127. Write the number in decimal without leading zeros. The `m=video`, `a=rtpmap` and `a=fmtp` lines must agree. `DESCRIBE` preserves this number. The encoding and parameter names are case-insensitive.

| Encoding in `rtpmap` | Required `fmtp` settings | RTP payloads | Where playback starts |
| --- | --- | --- | --- |
| [H264/90000](../server/h264.blood) | `packetization-mode=1` and `sprop-parameter-sets` with one SPS and one PPS. An optional `profile-level-id` must match. | Single NAL, STAP-A, FU-A | IDR |
| [H265/90000](../server/h265_sdp.blood) | One Base64 value each for `sprop-vps`, `sprop-sps` and `sprop-pps`. Optional `tx-mode=SRST` and `sprop-max-don-diff=0`. | [Single NAL, AP, FU](../server/h265.blood) | IDR or CRA |

Keep the codec and its parameter sets fixed for the life of a publication. Hakudo checks NAL types, minimum lengths and references between the parameter sets. It does not decode pictures or check the entire bitstream. The [H.265 subset](research/h265.md) requires a single layer in decoding order. Extra format parameters, decoding order numbers, PACI and broken link access (BLA) pictures are outside this subset.

## Why the relay waits for a complete frame

1. The [RTP parser](../server/rtp.blood) reads the sequence number, timestamp, SSRC, marker and payload. The [video parser](../server/video.blood) selects the codec for this path. Sequence numbers and timestamps can wrap. The relay discards duplicate and late packets. With B-frames, a later packet can have an earlier presentation timestamp. The relay forwards pictures in decoding order and keeps their timestamps.
2. The [stream state](../server/stream.blood) holds packets with the same timestamp until the marker arrives. A viewer cannot join a frame in progress. After loss or damage, the relay discards incomplete pictures and waits for the next complete keyframe. A changed parameter set ends the publication. So does damage that prevents the relay from verifying a fragmented parameter set.
3. The [send queue](../server/queue.blood) shares each packet body as `Shared<Bytes>`. The relay writes the SSRC chosen for this track and generation into the body once, leaving all other RTP bytes intact. It adds a `$` header per connection and advances by the number of bytes written. RTSP responses and RTCP follow the same ordering. A partial write must finish before another message can start.

An H.265 open group of pictures (GOP) may have only one IDR at startup. A later clean random access (CRA) picture can start playback too. A viewer joining or recovering at a CRA skips the associated RASL pictures that may need older references. A viewer already playing through that CRA keeps them. Skipping leaves gaps in the RTP sequence. [Between Hakudo relays](decisions/0020-h265.md#chained-relays), the last relay makes this choice for its viewers.

When the queue is empty, the relay can batch a frame of 2 to 64 packets up to 64 KiB including headers. It assembles the frame in 1 scratch buffer for the first viewer and rewrites only the headers when channel numbers differ. Each viewer can receive the same video bytes in a single send. If the OS accepts only part of the frame, the relay resumes at that offset using individual blocks. For frames outside the batching limits, it passes headers and bodies separately from the start.

When a publisher spreads packets across a frame, the first RTP packet waits for the last. The [packet timing tests](benchmarks/phase-4-pacing.md) measured time to first packet and time to complete frame separately at the viewer.

## AAC audio

The [AAC parser](../server/aac.blood) accepts AAC-LC with 1,024 samples per access unit (AU). An AU is one compressed audio frame. For the [FFmpeg subset](research/audio.md#aac), use `MPEG4-GENERIC` with `mode=AAC-hbr`, `sizelength=13`, `indexlength=3`, and `indexdeltalength=3`. Hakudo accepts `profile-level-id=1` and also tolerates an omitted profile field. It rejects other parameters such as `streamType`. The `config` value must match the sample rate and channels.

| Sample rate | Mono | Stereo |
| --- | --- | --- |
| 44,100 Hz | `1208` | `1210` |
| 48,000 Hz | `1188` | `1190` |

Hakudo also accepts FFmpeg's `56E500` suffix and returns the short form in `DESCRIBE`. It lists video first and preserves both payload types. Other format parameters, interleaved AUs, LATM, Opus and audio-only publishing are outside this [tested subset](research/audio.md).

A group contains one RTP packet with complete AUs or the packets of a single fragmented AU. Each header carries the AU size and a zero index or index delta. Fragments share a timestamp and repeat the full size. Only the last packet has the marker bit. The [audio receiver](../server/audio.blood) checks the sizes and marker before forwarding. A group can occupy up to 64 packets and 16 KiB including interleaved headers.

The relay drops incomplete, malformed or oversized groups. The next valid group can play without a new keyframe. The relay retains any video frame in progress. A packet over the RTP limit, a payload type mismatch or an SSRC change on either track still ends the publication.

A viewer that requests both tracks receives sound after the first complete keyframe and pauses both tracks during video recovery. The relay skips any group that began before the keyframe completed. A newly received packet can still contain samples with earlier timestamps. FFmpeg can pack over half a second of quiet audio in one packet. The relay preserves the original bytes, so the player may start with a short audio lead. Audio-only viewers do not wait for a keyframe.

## Track clocks

The relay terminates [RTCP](../server/rtcp.blood) on each connection. Each track has its own SSRC, sequence history, loss count, jitter and packet counters. By default the relay sends reports every 10 seconds when the queue is empty. A publisher gets a receiver report (RR) on each track that has sent a sender report (SR). A viewer gets SRs with the same CNAME and separate counts for completed packet writes and payload octets. Reports include SDES. Viewer feedback stays on that connection.

By default Hakudo uses the [publisher's clock mappings](../server/reports.blood) for viewers of both tracks as soon as both mappings are available. The relay sends an initial pair of SRs, which can have zero counts before the first media write. It advances video at 90 kHz and AAC at its sample rate. The shared time reference keeps report arrival delays from becoming an offset between tracks.

For a single track or while a mapping is missing, each clock advances from its own first completed RTP write. With this fallback, differences in packet arrival or grouping can affect synchronization. For a publisher that connects to Hakudo, the latest valid pair takes effect immediately. See the [Phase 9 checks](benchmarks/phase-9.md).

For a [pulled stream](rtsp-pull.md#check-audio-synchronization), each viewer of both tracks keeps the video clock already sent to that viewer. Hakudo adjusts audio relative to video, by at most 2 ms per report and 4 ms per second, to the nearest whole sample. During a correction the relay can schedule reports every 500 ms or keep a shorter configured interval. Media packets still carry their original RTP timestamps.

With `clock=sender`, the first valid pair sets the target, even when prior reports used approximate timing. A 100 ms error in this estimate takes about 25 seconds to correct once the pair arrives. Subsequent changes of more than 80 ms from the last accepted relative target leave that target in place. A new viewer starts from the latest available pair. An incorrect initial mapping can still cause persistent skew.

With `clock=arrival`, Hakudo estimates a common timeline once per upstream connection from the first complete AAC group and up to 12 complete video pictures. Every new viewer reuses it. The relay still acknowledges sender reports. Their timestamps do not change the estimate. See [how we tested clock changes](benchmarks/phase-10-pull.md#when-the-source-clock-changes).

## Connection lifetime and budgets

[Startup](../server/main.blood) sets up the listener and signal handling. The [event loop](../server/relay.blood) owns the connections and the [path table](../server/paths.blood). The [connection handler](../server/peer.blood) waits for socket readiness and checks deadlines on every pass. Each notification carries a connection number that stays unique even when the OS reuses a file descriptor (FD).

A pass allows up to 16 accepts, 16 new pull attempts, 16 receive operations per connection, and 64 send operations per connection. After writing 64 KiB, the relay defers the next write to the next pass. After offering at least 1,024 packets across paths, it defers remaining viewers to another pass, starting with the first deferred viewer. The relay resumes publisher reads once it has offered the ready video frame or audio group to every eligible viewer. A partial unit can stay buffered on the other track, and viewers can still have unsent data in their queues. Other paths can progress independently.

[Rationale for limits](decisions/0006-mvp-scope.md#initial-limits-for-testing) · [Connection and budget examples](development.md#set-connection-and-memory-limits) · [Settings](../server/limits.blood) · [Budget calculations](../server/budget.blood)

| Resource | Defaults and behavior at the limit |
| --- | --- |
| Input | Headers up to 16 KiB, SDP 64 KiB, RTP 1,472 B, and RTCP 4 KiB. Packet limits exclude the 4-byte interleaved header. A video frame has a limit of 128 KiB. An audio group has a separate limit of 16 KiB and 64 packets. Both include interleaved headers. |
| Time | 5 seconds for a TLS handshake, a fresh request deadline after authentication, 5 seconds for partial input, 10 seconds of publisher inactivity, and 60 seconds for a viewer session. The keyframe wait (`--idr-ms`) lasts 3 seconds from the first input after `PLAY`. It covers both IDR and CRA. |
| Send queue | Both tracks and control share 128 items, 128 KiB, and 250 ms. A partially sent block counts at its full size. By default, the relay closes any connection that cannot stay within all limits. |
| Per path | `--stream-bytes` defaults to 32 MiB for the source, bound send slots and shared RTP bodies. Old viewers draining on a reused path still count. |
| Process | `--process-bytes` defaults to 64 MiB for all paths, connection state, pending clients, input, control traffic and fixed reservations. |
| Connections | The default of 1,024 includes all publishers, viewers, connections in setup and one slot per configured pull, even between attempts. The effective cap is the smaller of `--max-connections` and the soft FD limit minus 16. |

For [outbound RTSP](../server/pull_client.blood), `--request-ms` limits each connect and request. Hakudo schedules `OPTIONS` after half the advertised session timeout. The interval defaults to 30 seconds and never exceeds 30 seconds. A missing response ends the attempt even if media keeps arriving. RTSP and RTCP traffic cannot extend the `--publisher-ms` media deadline.

### How the reservations work

Without pulls on plaintext loopback, the Apple Silicon build with Blood 0.0.30 reserves **3,304,040 B** at startup with all 1,024 default connections available. This covers 2 MiB for control and shutdown, 1,024 connection slots of 536 B, 67 path slots of 904 B and one source of 597,456 B. Increasing `--max-connections` to 10,000 with enough FDs and the same budgets raises startup to **8,110,656 B**. More connection slots leave room for fewer sources, so this configuration reserves 62 path slots. The `path_slots` field is an upper bound. The process also needs memory for connections and frames.

In protected mode the [process budget](../server/tls.blood) includes 2 MiB more at startup for TLS configuration and grants, 128 KiB per protected connection and an additional 256 KiB per handshake. The relay releases the handshake reservation on successful authentication and the remaining connection reservation at close. It releases both on a failed handshake. With 1,024 available slots, protected startup uses **5,399,384 B** on the same Mac. The remaining budget allows 65 path slots. See the [admission checks](benchmarks/phase-8.md) before estimating viewer capacity.

1. **Accept.** Reserve 128 send slots of 48 B, 2 KiB of initial input and 1 KiB for control per connection by default. Charge larger responses separately for any excess. Count both old and new input buffers during growth. If admission fails here, the socket closes with `event=refused`.
2. **Bind.** Count the queue against the chosen path as well. Keep room there for the largest combined video and audio assembly observed so far, with at least one 14-byte RTP packet plus overhead. If admission fails here, check `event=closed` for `status=503` and `stream_limit` or `process_limit`.
3. **Activate a path.** A source covers packet slots for both tracks, video batch storage, codec settings, SDP, publisher input and the path name. The audio slots cost 1,536 B per source, even for video-only streams. Each additional path reserves another source. Each path also reserves process space for one video frame and one audio group at the same time, up to 365,128 B with default limits. The reservation includes 32 B per packet and cannot exceed the path allowance left after the source and publisher queue.
4. **Forward.** Each shared body counts once on the path until the last reference goes away. Only the amount above the frame reservation costs extra process space. If a larger frame or retained data causes pressure, release the viewer holding the oldest RTP on that path, then try again. If necessary, release viewers preparing to play there. If the data still cannot fit, end that publisher.
5. **Release.** Return the queue charge when the connection closes. Release the path when the last member leaves. Keep the initial source reservation until the process stops.

With [pulls](../server/pull.blood), each mapping keeps its path, source, frame allowance, metadata and outbound connection budget through every retry. This includes a queue and input space for an SDP response. Startup requires room for at least one additional incoming client. One pull on the same Mac with default limits raises the startup reservation to **3,778,936 B**. Actual viewer capacity depends on the remaining budgets and the size of the media.

Blood 0.0.30 can round up the capacity of both vectors and byte buffers. At startup, the relay checks the capacity of an empty vector of the same type. It enforces the configured count and charges actual capacity to the budget. For input buffers, shared packets and frame batches, the relay [allocates zeroed bytes and clears the length](../server/budget.blood). It checks that the capacity matches the reservation.

The budget tracks application reservations. TLS reservations estimate library use. They cannot cap individual OpenSSL allocations. Allocator padding, stacks and OS socket buffers also fall outside the accounting. We measure RSS separately.

## Experimental recovery for slow viewers

For plaintext RTSP on macOS, run `./server/hakudo --resync 1` to try [dropping whole frames and resuming](../server/resync.blood). On Linux and in protected mode on either platform, `--resync 1` exits with code 2 before opening the listener. Both platforms default to disconnecting viewers that exceed the queue limits.

1. The relay estimates whether the next frame fits using the socket send buffer size `SO_SNDBUF` and unsent bytes `SO_NWRITE`. It subtracts writes from the last free space estimate and checks again before exceeding it. If space is short and no earlier item is pending, the frame waits in the existing queue for up to 250 ms by default. The relay checks every 10 ms while continuing to serve other connections.
2. If a frame cannot fit within the time, item, or byte limits, the relay drops frames it has not started writing on that connection and releases their references. It keeps a partially written frame through its final marker, even at an RTP boundary. It preserves the order of RTSP responses and RTCP. Bytes already passed to the OS cannot be recalled.
3. When the relay can resume, it starts at the next complete keyframe. If a keyframe arrives on the pass when a partial frame becomes writable, the relay first gives that write one pass to advance. Sequence numbers skip. Waiting for the next keyframe and draining old video in OS buffers both delay the return to live video.
4. The deadline from the first drop to the end of the recovery keyframe write is `--session-ms`, 60 seconds by default. Control requests can extend the normal session deadline only. The earlier deadline determines whether the reason is `resync_timeout` or `session_timeout`. The relay also disconnects on a timeout for a partial write or control response, or when one frame exceeds the queue limit.

The same queue can drop whole unsent audio groups. A partial audio write retains its remaining fragments. Dropping audio alone does not start video recovery. A viewer selecting both tracks skips audio while waiting for the recovery keyframe.

Free space is an estimate. A write can still be partial when the estimate looks sufficient. If the estimate is unavailable or the OS has 0 unsent bytes, the relay makes as much progress as possible with normal nonblocking writes. Recovery is not guaranteed. After a large sequence number gap, FFmpeg may reject the first RTP packet and fail to resume video even when the relay sends a complete IDR. See the [tests that isolated the effect of sequence numbers](benchmarks/phase-4.md#large-jumps-in-sequence-numbers).

## Monitor frame progress

Start Hakudo with `--health-ms 1000` for one snapshot per second per recording. The default is 0 (off). Use at least 100 ms and keep three intervals shorter than `--publisher-ms`. For a low frame rate, allow at least two normal frame periods per interval to avoid false alarms. Increase the publisher timeout if necessary.

For a stream with AAC, `event=audio_health` reports audio separately under the same `path_id` and `gen`. Track `aus` and `audio_age_ms` for complete audio units. Choose an interval longer than normal gaps between groups. For example, 33 AUs at 48 kHz span 704 ms, so the 100 ms minimum can give false alarms. Audio activity alone cannot reset video health.

Each `event=health` line describes one publisher generation. Group the lines by `path_id` and `gen`. In protected mode, `path_id` comes from the grants file. A plaintext stream has no configured ID and uses `path_id=0`. Use `gen` to find its publisher's connection in the same process. The generation and its counters change when a new publisher takes over a path.

| State | Meaning |
| --- | --- |
| `starting` | The publisher entered `RECORD` less than two intervals ago and has yet to complete a frame. |
| `flowing` | At least one frame completed in the last two intervals. |
| `stalled` | Two intervals passed since the last complete frame or since `RECORD` if no frame has completed. |

To diagnose a stall, compare consecutive snapshots. If `rtp` stops increasing, check the publisher and the connection. If `rtp` grows while `frames` stays flat, check `missing`, `damaged`, `duplicate`, `late` and `incomplete`. A duplicate packet can keep the connection open without advancing the video. A completed frame resets `frame_age_ms`. Both `health` and `source_end` count complete IDR pictures in `idr` and complete H.265 CRA pictures in `cra`. Check both for an open GOP. The `viewers` count includes clients waiting for a keyframe and those playing this generation. It excludes older viewers draining queued data. These counters measure relay input and session state. To confirm decoding, [check playback](development.md#verify-playback-without-a-display).

The relay reports snapshots through its existing log. It skips output when the log is full. Check `log_drops` before interpreting gaps. A stall report alone does not disconnect a publisher.

## Read the logs

The relay writes one [event](../server/events.blood) per line to stdout. The `token` field identifies a connection and `gen` identifies the publisher connection. In `ready`, `port` is the listen port. In `accepted` and `closed`, it is the incoming client's source port or `0` for outbound connections. Use the one-based `pull` number in [pull events](rtsp-pull.md#check-a-connection) to find the configured row. Match `gen` across publishers, viewers and `source_end` events. The relay omits stream names and Session values.

- In `closed`, check `reason` and `status` for the close reason and last RTSP response. The fields `peak_n`, `peak_bytes`, and `peak_ns` record the highest item count, byte count, and age of the oldest queued item. The `pending` field counts unsent items at close. The `tx` field counts bytes passed to the OS. Check the receiver for bytes actually delivered.
- In `closed`, `rtp` counts completed video packet writes and `audio_rtp` counts completed AAC packet writes. `audio_skipped` counts whole audio groups discarded for queue pressure.
- The `skipped` count includes frames omitted for a slow viewer and frames skipped while waiting to resume. It excludes RASL pictures omitted after a CRA. The `resumes` count records complete recovery keyframes handed to the OS. [Recovery tests](benchmarks/phase-4.md#video-recovery) check actual decoding separately.
- In `source_end`, `missing` counts missing sequence numbers, `duplicate` counts duplicates, `late` counts packets behind the highest sequence number, `damaged` counts packets classified as damaged, and `incomplete` counts unfinished frames discarded while buffered. Late arrivals do not reduce `missing`.
- For a publication with AAC, `source_end` adds `audio_rtp` for received packets, `audio_aus` for complete AUs, `audio_missing` for sequence gaps, `audio_damaged` for rejected groups and `audio_incomplete` for unfinished groups at a timestamp change or shutdown.
- In `idle` and `stopped`, `peak` is the highest total reservation and `peak_stream` is the highest charge on any single path.
- In `idle`, connections, references, bodies, and queued items drop to 0. The `bytes` and `stream` values return to their startup reservations. On SIGINT or SIGTERM the relay stops accepting connections and tries to finish writes for up to 250 ms. At `stopped` it releases fixed reservations as well. If `log_drops` is nonzero, the log cannot verify every event.
