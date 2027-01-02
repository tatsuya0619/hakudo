# ADR 0019. Give each configured RTSP source a reserved path

**Scope agreed on 2027-01-02 JST, implementation proposed for review** · [Plan](../phases/10-rtsp-pull.md) · [Protocol observations](../research/rtsp-pull.md) · [Checks](../benchmarks/phase-10-pull.md)

## Context

Some cameras serve RTSP to clients that connect to them. Until now, a publisher had to open a connection to Hakudo and send `ANNOUNCE`. A relay that connects to the camera must handle an offline source without blocking other streams or allowing another publisher to take over the camera's name.

## Scope

Accept an explicit [startup file](../rtsp-pull.md) with one local path and one numeric RTSP URL per row. Permit plaintext RTSP 1.0 over interleaved TCP on loopback or an isolated private IPv4 network. The owner deferred upstream credentials and encryption to a separate PR. Keep existing [client certificates and permissions](0017-protected-access.md), [video](0015-h264-compatibility.md) and [audio](0018-aac.md) limits.

## Proposal

- Connect at startup and keep one connection per mapping independent of the number of viewers. A protected listener requires a view grant for each local path. An operator controls the source file. Clients cannot request a new upstream URL.
- Store the mapping, retry timer and negotiation state in a [pull table](../../server/pull.blood). The first entries in the [path table](../../server/paths.blood) belong to these mappings until shutdown. Reserve a connection slot and charge the process and stream budgets before announcing readiness. An offline source still consumes its reservation.
- Use nonblocking connect and the existing poll loop. Negotiate `DESCRIBE`, one `SETUP` per track and aggregate `PLAY`. Publish locally only after `PLAY` succeeds. Use the existing publisher's frame assembly, RTCP, queues, health reporting and cleanup. Build a new downstream description with local track names.
- Keep the session alive with `OPTIONS`. Bound response time and media inactivity independently. After failure, close the connection and retry after 1, 2, 4, 8, 16 and then 30 seconds. A complete video frame resets the delay. Never follow a redirect or use a control URL to change the configured endpoint.
- Give each attempt a fresh connection number. End the old publication and let its viewers drain their queues within the existing deadlines. Require a fresh viewer connection to the replacement. Track formats, identifiers and clocks can all change.

## Alternatives

An external FFmpeg process could bridge a camera today. Requiring one process per source would add a runtime tool and put its connections and buffers outside Hakudo's limits. A second internal media pipeline would duplicate the checks for loss, timestamps and slow viewers.

Connecting on the first viewer would save bandwidth when idle. It would also make the first viewer wait for negotiation and make it harder to distinguish a healthy idle camera from an unreachable one. Releasing reservations between attempts could let new clients prevent recovery. The startup file makes the resource cost explicit and predictable.

## Consequences

Every configured source uses bandwidth even when nobody is watching. Adjust connection and memory limits for viewers and other publishers. Changing the mappings requires a restart. A failure on one path leaves other paths running. Client TLS ends at the relay, so the upstream network and the camera must both be trusted. Physical camera compatibility, authenticated sources, H.265 and on-demand pulls need separate evaluation.
