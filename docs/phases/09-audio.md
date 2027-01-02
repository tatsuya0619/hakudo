# Phase 9. Relay AAC alongside H.264

[Roadmap](../roadmap.md) · [Previous phase](08-protected-access.md) · [Goals](../vision.md)

Keep the [path and budget model](../decisions/0016-multiple-streams.md), the [H.264 packet contract](../decisions/0015-h264-compatibility.md) and [protected access](../decisions/0017-protected-access.md). Add one optional audio track to the same RTSP session. Hakudo forwards compressed media. Clients encode and decode it.

## Must

| Deliverable | Verification |
| --- | --- |
| Specify the AAC subset and evaluate Opus before choosing what to accept. | Inspect the pinned FFmpeg publisher and player on loopback. Compare the signaling, clocks and packet boundaries with the payload specifications. Test rejection of unsupported offers. |
| Negotiate each track independently under one path grant. | Exercise both media orders, single-track selection, arbitrary channel pairs, duplicate SETUP, collisions, missing sessions, denied roles and path changes. Check the normalized SDP. |
| Keep independent RTP reception, RTCP reports and sent counts. | Check sequence and timestamp wrap, duplicates, loss, SSRC binding, delayed sender reports, more than one sample rate and short writes. |
| Bound both assemblies and the shared send queue. | Interleave AAC fragments with video fragments. Check incomplete units, joins, pressure retries, slow readers, teardown and zero outstanding references. Keep video health independent. |
| Verify decoded sound and pictures. | Check real playback on plaintext and mutual TLS, reconnection and recovery after loss. Keep video-only CI on macOS and both Ubuntu architectures. |
| Measure synchronization over time. | Run at least 30 minutes on loopback at the default report interval. Compare decoded flash and tone timestamps on one timeline. Record coverage, worst offset and change between the first and last minute. Verify that a deliberate offset fails. |

## Sequence and decisions

1. Inspect FFmpeg traffic first. Define accepted SDP, aggregation and fragmentation from actual packets. Record the rationale and limits before broadening codec support.
2. Work on the parser, protocol tests and playback fixture separately. One integration owner controls session transitions, packet ownership, timing and scheduling. Reject overlapping channels before accepting media.
3. Exercise the real clients before committing to clock behavior. Packet arrival and first write can differ between tracks. Test a shared time reference from RTCP and document behavior when reports are absent.
4. Run short checks in CI. Run synchronization and the existing video load checks separately on an otherwise idle Mac mini. Review memory reservations, delivery and legacy results before calling the phase complete.

## Should

- Check 44.1 and 48 kHz, mono and stereo, audio-first publishing, single-track readers, quiet input with many access units per packet, and small packet sizes.
- Expose audio progress and gaps without including SDP, paths, credentials or payloads in logs.
- Give users a reproducible FFmpeg and FFplay example. Document where the measurements stop, including dummy output devices and loopback.

## Later

Audio-only publishers, multiple soundtracks, transcoding, other packetization modes, UDP and support for more codecs require separate review. Upstream pulls and H.265 belong to Phase 10. Binary distribution remains a separate decision.

## Review

Review the protocol limits, actual playback, loss handling, drift and regressions together. Investigate missing markers, clock jumps, drops or leaks before expanding the scope. If the evidence is incomplete, document the gap and keep the affected use case outside the verified scope. Wait for the owner's review before starting Phase 10.
