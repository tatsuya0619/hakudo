# Phase 10, RTSP pull

Let an operator map an upstream RTSP URL to a local path. Viewers use the same URLs and permissions as for a pushed stream. This part of [Phase 10](../roadmap.md#next-steps) uses the H.264 and optional AAC-LC support from [Phase 9](09-audio.md).

[Operator guide](../rtsp-pull.md) · [Protocol observations](../research/rtsp-pull.md) · [Design](../decisions/0019-rtsp-pull.md) · [Verification](../benchmarks/phase-10-pull.md)

## Must

| Requirement | Verification |
| --- | --- |
| Accept explicit local or private IPv4 addresses in a bounded startup file. Keep the listener defaults. | Reject duplicate names, malformed URLs, user information, public addresses, direct self-connections and missing view grants before readiness. Check that logs and downstream SDP omit upstream URLs. |
| Keep pulling each configured path over RTSP 1.0 and interleaved TCP. | Inspect actual DESCRIBE and SETUP replies. Test fragmented responses, channel assignments, sequence numbers, session identity, keepalive and data in the same read as PLAY. Reject redirects and cross-origin controls. |
| Use the existing frame, audio, report and queue handling. | Verify H.264 alone and with AAC. Decode both tracks through two relays. Check unauthorized and authorized viewers on a protected listener. |
| Keep audio continuous when the upstream clock changes. | Reproduce small corrections and large jumps in both directions. Check shared clock changes, missing reports and wrap. Compare direct and relayed playback with the [Phase 9 timing checks](../benchmarks/phase-9.md#decoding-and-offsets). |
| Let each source opt into an arrival estimate. | Default to sender reports. Use two paths to the same source with different clock settings. Verify AAC grouping, receiver feedback, reconnection and isolation. |
| Reserve the path, connection and memory across retries. | Test startup limits and publisher conflicts. Disconnect or stall one source while another stream continues. Verify backoff, fresh generations, clean shutdown and zero outstanding reservations. |
| Preserve push behavior and single-executable builds. | Run the full suite, playback checks and CI on Apple Silicon and both Linux architectures. |

## Sequence and decisions

1. Compare the SDP and transport fields that Hakudo and MediaMTX return. Confirm that the pinned Blood version supports nonblocking connect.
2. Separate upstream response parsing, SDP validation and the playback test. Keep the poll loop, source lifetime and budget changes together.
3. Exercise failure paths on loopback before the playback runs. Check the actual decoded output and compare it with the Phase 9 checks.
4. Separate initial A/V offset from changes during playback. Test the normal report interval and a shorter one, including a viewer already playing when both sender reports first become available.
5. Document the supported settings, trust boundary and recovery behavior. Review evidence and gaps before extending the protocol.

## Should

Check a second server implementation, short upstream session timeouts, mixed push and pull, and source replacement with different tracks. Keep automated tests independent of cameras and external services.

## Later

The owner chose plaintext upstream RTSP on loopback and on explicitly configured private IPv4 networks. Use an isolated, trusted network. Upstream authentication and encryption need separate review. [H.265](10-h265.md) is the other part of Phase 10. UDP, discovery, transcoding and binary distribution remain separate decisions.
