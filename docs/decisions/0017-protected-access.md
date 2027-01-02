# ADR 0017. Use one executable with static OpenSSL for protected RTSP

**Direction agreed on 2027-01-02 JST** · [Phase 8](../phases/08-protected-access.md) · [Client and build probes](../research/protected-access.md) · [Operator guide](../protected-access.md) · [Verification](../benchmarks/phase-8.md)

## Context

The [multi-stream relay](0016-multiple-streams.md) trusted every local client. On a LAN, clients need to verify the relay, and the relay must distinguish who may publish and watch each path. RTSP control, H.264 packets and RTCP reports share one connection. Exposing the existing listener would let any reachable client use it.

The owner chose one build per OS and CPU, with OpenSSL linked statically. We preserve the [runtime dependency goal](0005-dependencies.md) and the [single executable policy](0010-oss-distribution.md). The access rules and operating limits below are the Phase 8 implementation for review.

## Decision

- Keep plaintext RTSP on `127.0.0.1` by default. Explicit protected access selects **one** RTSPS listener on loopback or one private LAN IPv4 address. Reject partial settings before binding. Never retry with plaintext after a protected startup or connection failure.
- Use TLS 1.3 with mutual certificate verification. Require the server certificate to match the chosen IP. Clients also have to verify the server. Load a dedicated client CA, require direct issuance, and disable session caching and tickets. Use a separate identity per client. A single certificate can have several grants.
- Grant exactly one role on one path per row, keyed by the SHA-256 fingerprint of the verified client leaf certificate. Match the request origin and check permissions before path lookup. A valid but ungranted stream request gets the same `403` on absent, busy and active paths. An authorized client still has to follow the RTSP state machine. A replacement starts a new generation. Old viewers cannot follow it automatically.
- Read keys, certificates and grants once at startup. Changing them requires a restart, which also ends active sessions. This makes the time at which revocation takes effect explicit. There is no central identity service or per-request database lookup.
- Keep a numeric path ID in the grant file. Report it with the publisher generation and [frame progress](../relay.md#monitor-frame-progress) on the existing log. Two intervals without a complete frame signal a stall, even if RTP counters keep increasing. Logs can drop under backpressure. A health line cannot prove successful decoding.

## Implementation and cost

[Blood 0.0.30](../../server/package.blood) owns listener configuration, the event loop, admission, routing, authorization, accounting and diagnostics. A [small C adapter](../../server/tls.c) owns OpenSSL objects. It uses the configured credentials and trust store. It disables automatic OpenSSL configuration loading. No system certificate store, daemon, password prompt or privileged operation is needed. The server needs read access to the four files and permission to bind the selected address and port.

The [nonblocking state machine](../../server/tls.blood) follows OpenSSL's [read](https://docs.openssl.org/3.5/man3/SSL_read/), [write](https://docs.openssl.org/3.5/man3/SSL_write/) and [error handling](https://docs.openssl.org/3.5/man3/SSL_get_error/) rules. Either operation may require the opposite readiness event. A pending write retains the same bytes until it succeeds or the connection closes. The queue advances only by the count OpenSSL accepted. An interrupted operation during shutdown must still respect the drain deadline. Close notification is best effort. A client may see an abrupt close on error or timeout.

Handshakes use a connection slot, a deadline and a temporary memory reservation. [Reservations](../relay.md#how-the-reservations-work) estimate library overhead. RSS and socket buffers need separate checks. Each viewer has its own TLS session, so sharing a queued packet does not eliminate encryption per connection. Keep the macOS plaintext resync experiment off for TLS because its kernel socket estimate cannot describe buffered TLS writes.

The [Nix build](../../flake.nix) supplies OpenSSL 3.5.9 headers and archives. The [script](../../scripts/build) uses system libraries on macOS and static musl on Linux. This replaces the separate Linux release builds in [ADR 0013](0013-linux-playback.md) and [ADR 0014](0014-linux-static.md). Native Blood tests still use host libraries. CI runs the TCP and video checks on the executable users build. No release or distribution channel is implied.

## Alternatives

| Option | Benefit | Why we chose a different approach |
| --- | --- | --- |
| Private tunnel or TLS proxy | Keeps TLS outside the relay. | Requires another configured service and a trustworthy way to convey the client identity to the path checks. |
| Shared or dynamic TLS library | Smaller executable and potential system updates. | Adds a runtime dependency and a separate installation or packaging step on the target systems. |
| Separate plaintext and protected builds | Keeps the smallest possible local binary. | Doubles build choices for users and expands the test matrix. The [size probe](../benchmarks/phase-8.md#cost-of-including-openssl-in-the-executable) showed a smaller change in idle RSS than on disk. |
| Supply the TLS implementation in Blood | Keeps integration in one language. | Adds protocol implementation, verification and maintenance work outside the relay's scope. We could exercise established OpenSSL APIs on our target platforms. |
| Blood's AWS-LC package | Supplies native archives for several targets. | The [Linux arm64 probe](../research/protected-access.md#build-probes) needed glibc and did not link with the required musl target. |

## Follow-up

Static linking makes library updates part of server maintenance. Check [upstream security advisories](https://openssl-library.org/news/vulnerabilities/), update the pinned inputs, rebuild and rerun all three platform checks. Review the [matching license and notices](../../THIRD-PARTY-NOTICES.md#distributing-executables) before distributing any executable.

Revisit the decision if an actual deployment needs rotation without a restart, intermediate CAs, public network exposure, support for clients without mutual TLS, or stronger isolation of handshake resources. The current checks cover controlled experiments. Physical LAN performance, long-lived authenticated sessions and production hardening remain unverified.
