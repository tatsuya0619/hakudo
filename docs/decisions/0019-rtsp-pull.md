# ADR 0019. Give each configured RTSP source a reserved path

**Accepted on 2027-01-02 JST** · [PR #8](https://github.com/tatsuya0619/hakudo/pull/8) · [Plan](../phases/10-rtsp-pull.md) · [Protocol observations](../research/rtsp-pull.md) · [Checks](../benchmarks/phase-10-pull.md)

## Context

Some cameras serve RTSP to clients that connect to them. Until now, a publisher had to open a connection to Hakudo and send `ANNOUNCE`. A relay that connects to the camera must handle an offline source without blocking other streams or allowing another publisher to take over the camera's name.

## Scope

Accept an explicit [startup file](../rtsp-pull.md) with one local path and one numeric RTSP URL per row. The owner approved an optional playback clock per row for sources that lose the original timing. Permit plaintext RTSP 1.0 over interleaved TCP on loopback or an isolated private IPv4 network. The owner deferred upstream credentials and encryption to a separate PR. Keep existing [client certificates and permissions](0017-protected-access.md), [video](0015-h264-compatibility.md) and [audio](0018-aac.md) limits.

## Decision

- Connect at startup and keep one connection per mapping independent of the number of viewers. A protected listener requires a view grant for each local path. An operator controls the source file. Clients cannot request a new upstream URL.
- Store the mapping, retry timer and negotiation state in a [pull table](../../server/pull.blood). The first entries in the [path table](../../server/paths.blood) belong to these mappings until shutdown. Reserve a connection slot and charge the process and stream budgets before announcing readiness. An offline source still consumes its reservation.
- Use nonblocking connect and the existing poll loop. Negotiate `DESCRIBE`, one `SETUP` per track and aggregate `PLAY`. Publish locally only after `PLAY` succeeds. Use the existing publisher's frame assembly, RTCP, queues, health reporting and cleanup. Build a new downstream description with local track names.
- Keep the session alive with `OPTIONS`. Bound response time and media inactivity independently. After failure, close the connection and retry after 1, 2, 4, 8, 16 and then 30 seconds. A complete video frame resets the delay. Never follow a redirect or use a control URL to change the configured endpoint.
- Give each attempt a fresh connection number. End the old publication and let its viewers drain their queues within the existing deadlines. Require a fresh viewer connection to the replacement. Track formats, identifiers and clocks can all change.

## Timing for pulled streams

The default `clock=sender` and all existing two-field rows use the source's sender reports. Keep the [Phase 9 mapping](0018-aac.md#session-and-timing) for each incoming sender report. Source feedback, RTP packets and single-track playback stay independent of the corrections below.

For a viewer of both tracks, use the video clock already announced to that viewer as the reference. Project the latest pair of sender reports to one instant and calculate the audio position relative to video. A shift common to both clocks then cancels. A viewer joining with a complete pair starts at that position immediately. A viewer that has already received provisional times moves toward the first measured offset gradually.

Accept subsequent changes of up to 80 ms from the last accepted relative target. Keep the existing target across larger changes. Adjust by at most 2 ms per outgoing audio report and 4 ms per second, rounded to whole samples. While a correction of more than one sample remains, schedule the next pair within 500 ms, subject to the normal queue checks. This lets a small change settle even with a long regular report interval. A separate clock for each viewer covers late joins and queues that defer one report.

The bounds follow the [decoded timing checks](../benchmarks/phase-10-pull.md#when-the-source-clock-changes). A 2 ms step leaves room within the 5 ms frame interval tolerance. At 4 ms per second, several reports between packets carrying a second of AAC can contribute at most about 4 ms. An abrupt 80 ms change already spans the full marker tolerance. These are engineering choices for the tested inputs. They cannot guarantee player behavior or prove that a source clock is accurate.

### Optional arrival estimate

For `clock=arrival`, build a local reference once per upstream connection with both tracks. Use the time when the relay first classified the last packet in a complete group. A retry after memory pressure keeps that time. Add 1,024 ticks per AAC access unit to the group's first timestamp so that a packet containing many samples represents the end of the group at arrival. Count a fragmented unit once. For video, compare the arrival times and presentation timestamps through the first IDR or the first 12 complete pictures, whichever comes first. Use the picture with the largest delay relative to its presentation timestamp to reduce the effect of pictures sent ahead of display order.

Share the resulting reference across viewers. Keep validating sender reports and include their identifiers and times in receiver feedback. Ignore their time mappings for playback on this path. Starting another upstream connection discards the old estimate. No extra media queue is needed.

## Alternatives

An external FFmpeg process could bridge a camera today. Requiring one process per source would add a runtime tool and put its connections and buffers outside Hakudo's limits. A second internal media pipeline would duplicate the checks for loss, timestamps and slow viewers.

Connecting on the first viewer would save bandwidth when idle. It would also make the first viewer wait for negotiation and make it harder to distinguish a healthy idle camera from an unreachable one. Releasing reservations between attempts could let new clients prevent recovery. The startup file makes the resource cost explicit and predictable.

Applying every new report immediately made decoded timestamps run backwards when the upstream server revised its estimates. Freezing both tracks at join would ignore real oscillator drift. Testing each track against an independent limit can reject one side of a shared correction and create a new offset.

Automatic switching based on an apparent offset would also affect correctly timed sources when one track arrives late. In a [controlled delay test](../research/rtsp-pull.md#where-the-two-clocks-come-from) an arrival estimate introduced a large error. The operator can opt in for a known source without changing other paths.

## Consequences

A wrong initial offset can persist. A genuine change above the limit also needs a new viewer session to take effect. A source that preserves a reliable publisher time can avoid the [initial error](../research/rtsp-pull.md#where-the-two-clocks-come-from).

Every configured source uses bandwidth even when nobody is watching. Adjust connection and memory limits for viewers and other publishers. Changing the mappings requires a restart. A failure on one path leaves other paths running. Client TLS ends at the relay, so the upstream network and the camera must both be trusted. Physical camera compatibility, authenticated sources and on-demand pulls need separate evaluation. [ADR 0020](0020-h265.md) proposes H.265 support and explains how a relay handles an open GOP.
