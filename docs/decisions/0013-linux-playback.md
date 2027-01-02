# ADR 0013. Add Linux support and verify relayed video in CI

**Linux support and video tests approved on 2027-01-01 JST.** This extends the development environment and CI in [ADR 0012](0012-nix-ci.md). [ADR 0014](0014-linux-static.md) adds checks for a statically linked Linux build alongside the standard build.

[ADR 0017](0017-protected-access.md) replaces the glibc release build with a single static executable on Linux.

The [Blood 0.0.30 upgrade](../benchmarks/blood-0-0-30.md) replaces the original 0.0.26 pin. See the [current build instructions](../development.md#tools-and-test-environments).

## Context

Even after building for another OS, we need to run the server there and verify that viewers can decode the video. Connection and packet counts alone cannot detect differences in frame content.

## Decision

- Run [CI](../../.github/workflows/ci.yml) in parallel on macOS 26 arm64 and Ubuntu 24.04 x86_64 and arm64. On each CPU architecture, test the executable built there. We ruled out relying solely on cross-compilation and emulation because they can miss issues specific to the runtime environment.
- Keep Blood 0.0.26 in the [Nix development environment](../../flake.nix). The [pinned blood-flake](https://github.com/davidpdrsn/blood-flake/blob/fb4ddd63a51c01b5153880e4e68868e5d8d51c13/flake.nix) lacks Linux arm64 support, so pin the [official archive](https://github.com/anomalyco/blood/releases/tag/v0.0.26) by SHA-256 and use it with the standard library. Revisit the custom definition when upstream adds support.
- Keep the [policy of relying only on standard OS facilities for relay](0005-dependencies.md) on Linux. Use Ubuntu's Clang and glibc. Check the loader, shared libraries, and search paths in the [linkage check](../../scripts/check).
- In the [video test](../development.md#verify-playback-without-a-display), have 2 FFplay instances join a stream in progress. Compare the sequence of checksums for 180 frames from each viewer with a direct decode in the same environment. Keep comparisons within the same OS and CPU architecture to avoid comparing encodings produced on different platforms.

## Consequences

On Linux, test the default disconnect policy and reconnection. The [experimental mode that keeps connections open](0008-phase-5-scope.md) relies on macOS send buffer measurements, so Linux rejects `--resync 1`. Performance measurements, long runs, and [binary distribution](../release.md) on Linux require separate decisions.
