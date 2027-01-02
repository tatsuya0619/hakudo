# ADR 0009. Configure the connection limit and memory budgets independently

**Policy agreed on 2026-12-31 JST** · [Rationale for the initial limits](0006-mvp-scope.md#initial-limits-for-testing) · [Memory budgets](0004-buffer-management.md)

[ADR 0016](0016-multiple-streams.md) splits admission into accepting a socket and binding it to a path. Each path now has its own limit within the shared process budget.

## Context

Phase 3 allowed for 1 publisher, 1,000 viewers, and 23 connections in setup or transition. The implementation used 1,024 as both the default and the highest configurable limit. That prevented the relay from accepting connection 1,025 even when file descriptors (FDs) and memory were available.

## Decision and rationale

The [configuration option](../../server/limits.blood) `--max-connections` accepts a positive unsigned 64-bit integer. Keep the defaults of 1,024 connections, 32 MiB for streaming, and 64 MiB for the whole process. Increasing the connection limit leaves the memory budgets unchanged. We can now test whether the connection limit or the budget stops the relay from accepting connections while keeping the default conditions consistent.

1. Count all TCP connections, including publishers, viewers, and connections in setup. Leave 16 FDs in reserve. Use the lower of the configured value and `soft FD limit − 16` as the admission limit.
2. At [startup](../../server/main.blood), reserve the fixed costs for control and streaming. Before allocating the array, divide the remaining process budget by the size of one connection slot to check that all requested slots fit. Dividing first avoids integer overflow when multiplying a very large limit by the slot size. If the reservation cannot cover the actual capacity after Blood rounds it up, exit with code 2 before listening.
3. [When a connection arrives](../../server/relay.blood), check that there is room for its send slots, its initial receive buffer, and the largest frame observed so far. Log `connection_limit` if no slots remain or `memory_limit` if the budget is insufficient, then close the new connection.

## Alternatives considered and consequences

A larger fixed limit would impose the same constraint on another machine. Basing admission solely on memory would prevent users with a large budget from limiting concurrent connections. The server still allocates the connection state array at startup, so more slots increase the reservation even when the server is idle and listening. Consider allocating slots in stages if the cost of empty slots becomes a problem.

The [connection limit test](../../experiments/phase3/test_relay.py) checks admission, rejection, continued streaming, and slot reuse. Keep the viewer counts in the [Phase 5 tests](0008-phase-5-scope.md#phase-5-test-conditions) and the conditions of earlier performance comparisons unchanged. See also [startup examples and log interpretation](../development.md#set-connection-and-memory-limits).
