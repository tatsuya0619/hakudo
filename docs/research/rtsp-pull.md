# Pulling H.264 and AAC from an RTSP 1.0 source

[Setup](../rtsp-pull.md) · [Design](../decisions/0019-rtsp-pull.md) · [Playback checks](../benchmarks/phase-10-pull.md)

## What two servers returned

On 2027-01-02 JST we used FFmpeg 9.0.2 to publish synthetic H.264 and 48 kHz stereo AAC-LC over TCP to [Hakudo after Phase 9](https://github.com/tatsuya0619/hakudo/tree/ce75efd2ca893a123c4bb5b5dee6da6b307714b7) and the [Phase 2 MediaMTX v1.23.0 binary](../benchmarks/phase-2.json). We issued `DESCRIBE`, two `SETUP` requests and aggregate `PLAY` over loopback on the Mac mini. The [pull playback test](../../experiments/phase10/playback.py) exercises both servers.

| Field | Hakudo | MediaMTX |
| --- | --- | --- |
| Description base | Absolute RTSP URL ending in a slash | Same form |
| Video and audio controls | `trackID=0` and `trackID=1` | Same pair |
| Audio mapping | `MPEG4-GENERIC/48000/2` | `mpeg4-generic/48000/2` |
| AAC parameters | `AAC-hbr` with config `1190` | Same config, reordered fields and `streamtype=5` |
| Transport | TCP unicast, channels 0–1 and 2–3, separate hexadecimal SSRCs | Same form |
| PLAY reply | Session and range | Session and RTP-Info |

The [publisher parser](../../server/sdp.blood) expects FFmpeg's `streamid` controls on `ANNOUNCE`. A [separate description parser](../../server/pull_sdp.blood) retains the upstream controls for negotiation. Both use the same video and audio checks. Pull accepts the extra AAC stream type observed above, consistent with the [AAC-hbr example in RFC 3640](https://www.rfc-editor.org/rfc/rfc3640.html#section-3.3.6). Viewers receive newly generated SDP with local control names.

## Supported descriptions

- Use CRLF lines, `v=0`, an IPv4 origin with numeric session ID and version, a nonempty session name and `t=0 0`. Include `c=IN IP4` with an IPv4 address at session level or for each track. The SDP address never selects a socket destination.
- Describe one video track and optionally one audio track, in either order. Use port 0, `RTP/AVP` and one distinct dynamic payload type from 96 to 127 per track. Give each track its own `a=control`, `a=rtpmap` and `a=fmtp`.
- Use [H.264 at 90 kHz](../relay.md#why-the-relay-waits-for-a-complete-frame) with packetization mode 1 and matching SPS and PPS. For sound use [AAC-LC](../relay.md#aac-audio). An unsupported track fails the description as a whole.
- The parser skips a limited set of descriptive fields including `i=`, AS and TIAS bandwidth, range, frame rate, frame size, SSRC, tool, type, `sendonly` and `x-` attributes. Other extensions may prevent setup. See the [SDP examples and rejection cases](../../server/pull_sdp_tests.blood).

## Connection and session rules

Blood 0.0.30 provides `std.sys.Net.connect_start` and `connect_finish`. The [poll loop](../../server/relay.blood) handles immediate completion, readiness, refusal and a deadline. The [connection tests](../../experiments/phase10/test_pull.py) leave one endpoint silent while another path continues. A closed destination may fail immediately or time out.

The operator chooses `127.0.0.1` or a numeric [private IPv4 address](https://www.rfc-editor.org/rfc/rfc1918.html#section-3). For control URLs the client tries `Content-Base`, `Content-Location`, then the requested URL in [RTSP precedence order](https://www.rfc-editor.org/rfc/rfc2326.html#appendix-C.1.1). A missing session control or `*` uses the base. A relative track name appends a path segment, adding a slash if needed. A [query-only reference](https://www.rfc-editor.org/rfc/rfc3986.html#section-5.2.2) replaces the query and keeps the path. Rooted paths and absolute RTSP URLs must resolve to the configured IP and port. The client has no DNS or redirect step.

The [response parser](../../server/pull_response.blood) checks the RTSP version, status, sequence number and framing. Setup requires a stable [session ID](https://www.rfc-editor.org/rfc/rfc2326.html#section-12.37) and one pair of consecutive [interleaved TCP channels](https://www.rfc-editor.org/rfc/rfc2326.html#section-10.12) per track. A server may change the requested pairs if they remain disjoint. The relay binds any SSRC supplied by the source. It handles responses and media blocks on the same connection. A successful keepalive does not count as a media packet.
