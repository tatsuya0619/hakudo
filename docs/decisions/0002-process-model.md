# ADR 0002. Run the first relay in a single process

**Accepted on 2026-12-30 JST** · [Scope](0001-use-blood.md)

## Context

The proposed minimum setup has one publisher, one path, and many viewers. RTSP control messages and RTP/RTCP share a TCP connection. If different components read and write the socket, they must coordinate responses with video writes already in progress.

## Options

| Process model | CPU use and benefits | Communication and failure costs |
| --- | --- | --- |
| Single process | Components can share references in one address space. Multiple threads can use more cores if needed. | One loop can use at most one core. A crash disconnects everyone. |
| Separate processes by role, such as accepting connections, receiving data, or sending data | Each role can have its own privileges. Management can restart independently. | We must preserve the order of control messages and video, track connection ownership, and handle IPC backpressure. A failure in a shared receiver affects all viewers. |
| Assign groups of connections to workers | We can spread viewers of one stream across cores. A worker restart affects only its connections. | Each worker needs the stream data. We must reclaim shared memory, balance the load, and handle reconnects. |
| Separate processes by stream | Each process handles one path. Other paths are easier to isolate from crashes and restarts. | The listener must route connections by path. Load concentrated on one popular path stays in a single process. |

## Decision and rationale

Separate control, input, and delivery in the code and run them in the same process at first. Decide on [concurrency](0003-concurrency-model.md) independently of the process count. With one path, we want to avoid IPC for video data and make [reference lifetimes](0004-buffer-management.md) easy to track.

The [child process and shared memory prototype](../research/blood.md) tested monitoring startup and exit, using pipes, and passing 4 B. Sending a payload through a pipe adds transfers and queues. A shared mapping would require write completion notifications, generation numbers, reader progress tracking, and cleanup when a worker stops. We also have yet to verify whether Blood can borrow a regular slice for sending directly from a shared mapping.

## Consequences and when to revisit

Keep connection failures local to the affected connection. Clients must reconnect after a process failure. We do not guarantee partial restarts or handoff of existing connections. Consider separate processes by role if we need independent privileges or restarts, or by stream if we need to isolate multiple streams. If one stream accounts for most of the load, first compare dividing the work within a process with using separate workers. Before changing the model, check IPC volume, wait times, unreclaimed resources, and the impact of a process stopping.
