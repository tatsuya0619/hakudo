# ADR 0014. Add a statically linked musl build for Linux

**Static build agreed on 2027-01-01 JST.** This extends the Ubuntu builds and checks in [ADR 0013](0013-linux-playback.md). Linux distribution remains undecided.

[ADR 0017](0017-protected-access.md) makes static musl the only Linux release build and adds static OpenSSL.

The [Blood 0.0.30 upgrade](../benchmarks/blood-0-0-30.md) replaces the original 0.0.26 pin. See the [current build instructions](../development.md#tools-and-test-environments).

## Context

The standard build needs only one executable, `hakudo`. It uses the host's glibc and dynamic loader. Link the required C library code into the executable so users can try it on systems without these components.

## Decision

- Keep the standard build and its linkage checks. Moving entirely to a static build would change the existing development environment and tests with glibc.
- Use the [Blood 0.0.26 musl targets](https://github.com/anomalyco/blood/blob/v0.0.26/compiler/drive_core/toolchain/link_exec.blood#L133-L164) on Ubuntu 24.04 x86_64 and arm64. In the [Nix development environment](../../flake.nix), set `BLOOD_MUSL_SYSROOT` to the musl sysroot from the pinned nixpkgs.
- Keep the [static build](../development.md#build-a-static-linux-executable) output separate from the standard build. CI checks the executable's architecture and linkage, then uses it to test TCP connections and verify decoded video from 2 FFplay instances.

## Consequences

In a [follow-up test on Ubuntu](../research/distribution.md#follow-up-test-of-static-linking-on-ubuntu), the static build responded even when the environment hid the shared libraries required by the standard build. The static build still depends on the target CPU and the Linux kernel. Updating musl requires a rebuild. Support for more distributions and [binary distribution](../release.md) require separate decisions.
