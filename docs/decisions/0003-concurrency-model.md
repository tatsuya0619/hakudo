# ADR 0003. Use nonblocking I/O and assign an owner to each connection

**Accepted on 2026-12-30 JST** · [Process model](0002-process-model.md)

[ADR 0016](0016-multiple-streams.md) describes how the event loop shares delivery work across paths.

## Context

When a TCP peer stops reading or a write completes only in part, waiting for one viewer can stall other viewers and RTSP requests. The relay must choose work that can proceed while preserving order on each connection.

## Options

| Option | Benefits | Costs |
| --- | --- | --- |
| A task per connection | We can write sequential code and keep read and write waits local to the connection. | Waiting tasks hold resources. We need publisher notifications, queues, and coordination for shutdown and cancellation. We must also test what happens when the pool runs out of resources. |
| A single event loop | Serial updates to connection state and write offsets let us track read and write order and queue contents. | Expensive parsing or fan-out that takes O(number of viewers) time can delay everyone. We must manage fairness and deadlines ourselves. |
| Multiple loops and a fixed number of workers | We can use multiple cores and divide the load among groups. | We must coordinate notifications, transfer ownership, restore ordering, reclaim resources at shutdown, and handle uneven load. |

## Decision and rationale

Start with one event loop using [std.sys.Poll](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/poll.blood#L578-L631), which uses kqueue on macOS. Make every socket nonblocking. With [level-triggered notifications](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/poll.blood#L47-L65), the loop keeps receiving events while a socket remains readable or writable. The required components worked in the [pause and resume test](../research/blood.md). We have yet to compare the performance of a single loop with the alternatives.

- Give the same owner control of the socket, parser, write order, and [buffer references](0004-buffer-management.md). Put control responses and media in one ordered send queue. Never insert another message into a partially written block.
- Limit how many bytes the loop can read and write and how many viewers it can serve in one iteration. Defer the rest to the next iteration. Charge packets still being distributed to the budget and preserve packet order within each stream. Check control requests and expired deadlines on every iteration. Never wait past the next deadline.
- On `WouldBlock`, save the write offset and wait for a writable event. Unsubscribe from writable events when the write completes. On error, EOF, or timeout, deregister the socket, close the connection, and release its references. Include a generation number in the token so that stale events already returned by the poller cannot reach a new connection that reuses the slot.
- Keep logging and expensive parsing from blocking the loop. If another thread handles them, bound the queue and avoid waiting indefinitely when it fills. At shutdown, stop accepting connections, process work until the deadline, and reclaim unsent data.

## Consequences and when to revisit

Check whether one core saturates, loop iteration time and p99 increase together, or a particular stream accounts for most of the load. If parsing dominates, evaluate a fixed number of workers. For multiple streams, evaluate a loop per stream. If fan-out for one stream dominates, evaluate a loop per viewer group. The [lock test](../benchmarks/phase-1.md) covered only workers contending for the same lock on every operation. That result alone gives us no reason to rule out tasks.
