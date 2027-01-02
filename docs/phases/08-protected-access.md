# Phase 8. Protected LAN access and stream health

[Roadmap](../roadmap.md#next-steps) · [Phase 7](07-multiple-streams.md) · [Stream ownership](../decisions/0016-multiple-streams.md) · [Verification](../benchmarks/phase-8.md)

**Goal.** Let an operator give one client permission to publish a stream and another permission to watch it across a controlled LAN. Identify a stream that has stopped producing complete video frames. Preserve the local workflow and the default listener on `127.0.0.1`.

## Agreed approach

Use [one executable with statically linked OpenSSL](../decisions/0017-protected-access.md) on each platform. Test the [explicit RTSPS listener](../protected-access.md) with direct client certificates. Keep the existing plaintext loopback default. Use the same Linux musl binary for both modes. Record the additional memory, CPU and delivery latency separately from the historical plaintext comparisons.

## Must

| Work in dependency order | Evidence needed for review |
| --- | --- |
| Review the transport, how the relay identifies clients, and the trust placed in each host. | Check the [actual FFmpeg and FFplay builds](../research/protected-access.md). Record dependencies, how to provision access, how to revoke it and what happens with incomplete configuration. Keep plaintext on loopback. |
| Decide access before looking up a stream or reserving a publisher slot. | Check publish and view permissions independently for two paths. Cover an absent path, a busy path, replacement, a reused slot and requests on an existing session. Rejection must disclose no stream description and leave the next authorized operation possible. |
| Protect RTSP control, interleaved RTP and RTCP across the network. | Exercise real traffic with allowed clients. Observe rejection of unauthorized clients. A failed setup must never open a fallback listener. Check handshake deadlines, slow readers, simultaneous paths and resource cleanup. |
| Show operators which stream stopped making progress. | Stop a publisher's input while another keeps sending. Repeat with packets arriving but no complete frame. Correlate a numeric path ID and publication generation with frame progress, viewers and packet counters. Test recovery, replacement and a blocked log reader. Keep names, credentials and request bodies out of the log. |
| Preserve the [local workflow](../development.md#required-pr-and-ci-checks). | Run the existing checks on Apple Silicon and Ubuntu x86_64 and arm64. Keep the static Linux playback check. Compare ordered decoded frames against the reference and repeat the join, recovery and restricted-reader cases on the Mac. |

## Should

- Give operators a reproducible example with synthetic video, two different client identities and a way to test denial.
- Check both sides of the client and server trust boundary. Separate failures before a session starts from a refusal to access a path.
- Keep CI self-contained. Use temporary test credentials and local endpoints. Report actual coverage for each build.

## Later

Defer certificate reload, public internet access, a remote metrics service, TLS-specific slow-reader recovery and any binary release. Keep the existing local video and recovery tests in place. Compare TLS clients against the same executable, input, budgets and viewer count in plaintext mode.

## Risks and limits

Phase 7 permits the same path to change owners while old queues drain. Authorize each new connection and keep health data with the current publication. A connection that consumes resources before authentication must still count toward the limits. A packet arriving on time does not prove a video frame was completed. Check those conditions independently.

Loopback tests can exercise both ends of protected transport. They cannot demonstrate reachability between physical hosts or establish LAN performance. Record any separate host test with its actual setup. Do not use real footage or change a machine's network services to run CI.

## Exit and handoff

Review the access rules, trust boundary, recovery instructions and delivery evidence together. Keep off-host use disabled if identity, confidentiality or path isolation remain unresolved. Review the [native dependency and build results](../benchmarks/phase-8.md) against [ADR 0005](../decisions/0005-dependencies.md). Keep the [distribution decision](../decisions/0010-oss-distribution.md) separate. Audio, upstream sources and H.265 remain in later phases.
