# ADR 0004. Share immutable payloads and bound send queues

**Accepted on 2026-12-30 JST** · [Concurrency](0003-concurrency-model.md)

[ADR 0016](0016-multiple-streams.md) scopes shared packets and send queues to one path and tracks their total cost across the process.

## Context

We want to deliver one packet to many viewers. Sharing the payload reduces copies, but the relay cannot free an old payload while the last viewer still has a pending write. If several viewers stall at different offsets, per-connection limits alone make it hard to control the total memory they retain.

## Options

| Option | Benefits | Costs |
| --- | --- | --- |
| Copy the payload for each connection | Each connection can release its own copy and track its own memory use. | We allocate and copy the same data for every viewer. |
| Use `Shared<Bytes>` with a write offset per connection | We keep one copy of the payload and can use different channels and write offsets. | We must maintain reference counts. Slow viewers retain old data. |
| Use a fixed-size ring with read offsets | We can size the storage in advance and reuse it. | We must track wraparound and generations and handle writers catching up to slow readers. We cannot overwrite data during a send. |

## Decision and rationale

Use the sharing model tested in the [prototype](../research/blood.md). [MediaMTX](../research/mediamtx.md) also shares queued payloads. The main points of comparison are how each relay combines the header and payload for each viewer and how it limits pending writes.

1. The receiver checks the length and memory budget before allocating the payload. It makes changes common to all viewers, such as rewriting the SSRC, before sharing the data. It then moves the payload into `Shared.new` and never modifies it again.
2. The publisher checks each connection's limits. It queues a reference, channel, length, write offset, and the time the item first entered the queue. After queuing the items, it drops its own reference. If a queue rejects a reference, return and release that reference as well.
3. Borrow the payload with `with` only during a send. Pass the `$` header and the payload separately. Advance by the number of bytes the OS accepted. Count each partially written item in full until the write completes.
4. Release the connection's reference exactly once on every path, including successful writes, disconnects, and abnormal exits. Free the payload when the last reference goes away. For reuse, return the payload to a pool within the budget only if `try_unwrap` succeeds. On failure, release the returned reference without waiting for reclamation.

## Limits and behavior under memory pressure

| Scope | What counts | Action before exceeding a limit |
| --- | --- | --- |
| Connection | Item count `N` including writes in progress, sum `B` of full block lengths, and age `T` of the oldest item. Charge each connection the full length of each shared payload. | Check count and bytes before enqueueing. Check deadlines even when no new data arrives. Close only the viewer connection that cannot stay within the limits. |
| Stream | Total `S` of allocated capacity for distinct payloads, sharing metadata, queue slots per connection, storage for late joiners waiting for an IDR, partial reads from the publisher, and storage awaiting reuse | Shrink the pool of free buffers, then release references held by slow connections retaining old payloads. If that does not free enough memory, end the affected stream and log the reason. |
| Process | Budget `G` for all streams, connections being set up, parsers, control responses, RTCP, logs, and other costs, plus connection count `C` | Reject new connections and streams if the relay cannot reserve enough memory. Reserve room for cleanup and keep other streams' reservations intact. |

**Example with provisional values.** With `N = 512`, `B = 512 KiB`, `T = 2 s`, and 1,204 B per item, 1 connection can hold at most `min(512, floor(524288 / 1204)) = 435` items. A partial write still counts at its full length. If 1,000 viewers wait for the same 435 items, we need only 435 payloads but up to 435,000 slots for references and related data. If we preallocate fixed-size queues, the budget must cover all 512,000 slots, including empty ones.

Charge each payload to `S` only once at its actual allocated capacity, even if it uses fewer bytes. Limit `C` to the smaller of the available file descriptors after reservations and the number of connections that fit in the remaining `G` budget. Reserve memory before allocating and check the actual capacity against the reservation. The application budget alone cannot bound RSS or total host memory because it excludes costs such as allocator overhead, thread stacks, and OS socket buffers. Choose settings based on actual inputs and memory use in Phase 2.

## Consequences and when to revisit

[MediaMTX drops new arrivals when a queue fills](../research/mediamtx.md), which helps keep connections open. We prioritize limiting the impact on healthy viewers, releasing old references promptly, and giving a clear reason for each disconnect. If we abandon a partially written block and start the next one on the same connection, the receiver loses track of block boundaries.

If disconnects and reconnects cause too much loss, compare dropping whole unsent frames and resuming at the next IDR. The [allocation test](../benchmarks/phase-1.md) still showed metadata allocations when we reused 1 slot. If allocations or reference operations dominate under real load, compare pools within the budget and fixed slots.

## Changes tested in Phase 4

[Frame batching](../benchmarks/phase-4.md#effect-of-each-change) combined headers and payloads in a shared scratch buffer only for eligible frames. We also [tested an optional mode](../benchmarks/phase-4.md#video-recovery) that drops frames before their first write. For [Phase 5 testing](0008-phase-5-scope.md), we kept sharing and the queue limits and made an exception for frame batching on the send path.
