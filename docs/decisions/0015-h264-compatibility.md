# ADR 0015. Preserve H.264 packet order and the publisher's payload type

**Accepted on 2027-01-02 JST** · [PR #3](https://github.com/tatsuya0619/hakudo/pull/3) · [Multiple streams](0016-multiple-streams.md)

These decisions revise the input limits and compatibility guidance in [ADR 0006](0006-mvp-scope.md). The original benchmark settings remain in use. [ADR 0018](0018-aac.md) preserves the video contract and adds a separate audio payload type. [ADR 0020](0020-h265.md) proposes H.265 as another choice for the video track.

## Context

The [input checks](../benchmarks/phase-6.md) isolated two failures. With B-frames, a packet could arrive in sequence with an earlier presentation time. The relay classified it as late and made viewers wait for another IDR. With FFmpeg's default packet size, the relay could close the publisher before a viewer joined. A successful FFmpeg exit alone missed the first failure.

## Decisions

### Keep packets in decoding order

[RFC 3550 §5.1](https://www.rfc-editor.org/rfc/rfc3550.html#section-5.1) allows RTP timestamps to move backwards in transmission order. [RFC 6184 §6.3](https://www.rfc-editor.org/rfc/rfc6184.html#section-6.3) defines the decoding order for H.264 packetization mode 1. For example, consecutive packets can finish pictures with timestamps 0, 9000, 3000 and 6000.

Use the sequence number to detect duplicates, late packets and gaps. A change of timestamp begins a picture. The marker ends it. Keep the existing checks for missing fragments, reused timestamps immediately after a marker and changed parameter sets. Sorting by presentation time would move some pictures ahead of the references they need and require extra buffering.

A viewer's [RTCP sender report](https://www.rfc-editor.org/rfc/rfc3550.html#section-6.4.1) pairs the report time with a running RTP clock. Estimate that clock from the timestamp of the first RTP packet fully written to the viewer and the elapsed monotonic time at 90 kHz. Recomputing the offset from every picture would introduce jumps with B-frames. This estimate assumes a live source at normal speed. It does not track drift or clock resets at the publisher. Revisit the mapping before synchronizing multiple tracks.

### Accept a bounded RTP packet in one piece

The [FFmpeg RTSP muxer](https://ffmpeg.org/ffmpeg-protocols.html#rtsp) defaults to 1,472 bytes. Use this as the default and maximum for `--rtp-bytes`. Keep smaller values available. Count the complete RTP packet and exclude the 4-byte interleaved header. The frame and send queue budgets still include those headers.

Reject a larger length as soon as the header arrives. Splitting packets would require rewriting fragments and sequence numbers. Accepting the full 16-bit interleaved length would expand the input envelope without evidence that our use case needs it.

### Bind one H.264 payload type per publication

Accept one number in the [dynamic range 96–127](https://www.rfc-editor.org/rfc/rfc3551.html#section-6) and require the same number in `m=video`, `a=rtpmap` and `a=fmtp`. Match the encoding and format parameter names [without regard to case](https://www.rfc-editor.org/rfc/rfc8866.html#section-5.14). Preserve the case of values such as Base64 parameter sets.

Store the number with the validated video description. Advertise it in DESCRIBE and verify it on every RTP packet before updating reception state. Mapping all input to 96 would require a second mapping and a per-packet rewrite. Continue changing only the SSRC inside the RTP packet.

### Explain failures locally

Keep RTSP 415 for unsupported ANNOUNCE requests. Report [specific close reasons](../relay.md#input-diagnostics) from a fixed vocabulary. Reject unsupported tracks before reserving the stream. Silently skipping audio could leave a publisher believing that viewers receive it. If even the error response exceeds the send budget, preserve the queue or memory failure in the log.

## Consequences

The relay still forwards a single H.264 video track over TCP on loopback. Tests must cover both the original input and the new defaults. Use the original input for before-and-after load comparisons so encoding and packet counts stay fixed. Keep the two playback references separate because enabling B-frames can change decoded pixels.
