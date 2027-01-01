# ADR 0001. Use Blood for local relay experiments

**Accepted on 2026-12-30 JST** · [Phase 1 research](../research/index.md)

## Context

[Our goal](../vision.md) is to see how much we can limit memory growth and p99 relay latency without re-encoding the video. For Blood to be a viable choice, the relay must keep serving other connections when a viewer falls behind. It must also retain each buffer until the last reader releases it.

## Options

| Option | Benefits | Costs |
| --- | --- | --- |
| Use Blood 0.0.26 for a limited scope | The [prototype](../research/blood.md) passed references between owners, resumed writes, and released references. We can test our hypothesis directly. | The ownership checker and libraries are still maturing. We must handle version changes and implement RTSP. |
| Keep using MediaMTX | Its [support for publishing, playback, and error handling](../research/mediamtx.md) gives us the shortest path to a working relay. | Evaluating our own buffer management would require changes or extra instrumentation. |
| Run the experiment in another language such as Go | In Go, we could use gortsplib for protocol handling. | We would have to separate protocol handling from the existing send path. We would still need a separate experiment to test our hypothesis about Blood. |

## Decision and rationale

Pin Blood to 0.0.26. Limit the experiment to plaintext TCP over IPv4 loopback on a trusted Mac mini with a single user. A small prototype verified the features most likely to block the initial work. Performance gains and safety remain open questions. [Blood's security policy](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/.github/SECURITY.md?plain=1#L25-L40) documents known limits of the ownership checker and states that its cryptography has yet to undergo an audit.

## Consequences and when to revisit

- Use [Phase 2](../phases/02-benchmark.md) to measure MediaMTX. Choose the scope of the Blood MVP based on the results.
- External access, untrusted input, and production authentication and encryption are out of scope. Other processes on the same host can connect.
- Revisit the decision if we can reproduce data corruption, leaks, or stalls in a required feature, fail to meet the [distribution requirements](0005-dependencies.md), or cannot maintain the code needed for safety. Use a minimal reproducer to compare further investigation, a narrower scope, a different language, and stopping the project. A language change requires separate approval.
