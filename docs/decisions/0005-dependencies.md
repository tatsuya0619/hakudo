# ADR 0005. Evaluate distribution files and runtime dependencies separately

**Accepted on 2026-12-30 JST** · [Version pinning and distribution research](../research/distribution.md)

[ADR 0017](0017-protected-access.md) extends the dependency review to static OpenSSL and explicit credentials for protected access.

**Update on 2027-01-01.** [ADR 0010](0010-oss-distribution.md) adopted the stretch goal below as the Mac distribution policy. The requirement for runtime dependencies still applies.

## Context

We want to keep installation simple. A single executable may require users to install libraries separately. A standalone executable may also link dynamically to libraries that ship with the OS. We distinguish development tools, linked code, and startup requirements.

## Options

| Option | Benefits | Costs |
| --- | --- | --- |
| Rely mainly on the OS and Blood standard library | Users on the target macOS version have less to install. We can inspect what the executable links against. | We must limit RTSP support and maintain our own parser and tests for error cases. |
| Bundle external packages or static libraries | We can use existing implementations and may still be able to ship a single file. | We must check licenses and rebuild for updates. With FFI we must also manage ABI compatibility and reference lifetimes. |
| Require dynamic libraries or a service in front of the relay | We can separate components and update them independently. | Users must install more software and manage version compatibility. Operations become more complex and there are more points of failure. We must also measure communication costs if another service terminates connections. |

## Decision and rationale

For a build that lets users try plaintext relay on the target Mac, prioritize runtime dependencies because they directly affect how much users must install. The Phase 1 test program met both conditions.

1. **Requirement.** Hakudo must relay video using only its own code and standard OS facilities. External tools and shared libraries that do not ship with the OS count as runtime dependencies even if we bundle them. Dynamic linking to macOS `libSystem` is acceptable. Fully static linking is optional.
2. **Stretch goal.** Require only one executable to start the relay. If safety or fault isolation requires multiple executables, review the rationale and installation steps before choosing the file count. Allow separate documents for license notices and similar information.

We count Blood, its standard library, and Command Line Tools for development separately. The same applies to Python, FFmpeg, and FFplay for testing and MediaMTX for comparisons. We allow external packages at build time. For each addition, record the version, purpose, required permissions, redistribution terms, maintenance status, and alternatives.

## Phase 3 verification

The [server package](../../server/package.blood) uses `std.os.Libc` from Blood 0.0.26, so it declares `ffi: Ffi {}`. It uses that library for peer ports, socket options, file descriptor limits, and logging. We added no custom foreign function declarations or third-party libraries.

In the [release build test](../benchmarks/phase-3.md), `otool -L` listed only `/usr/lib/libSystem.B.dylib` as a dynamic dependency. The server required no configuration file. It started and relayed video with only `PATH=/usr/bin:/bin` in the environment. Distribution to another Mac without a development environment remained untested.

## Phase 5 verification

For the [distribution check on the development machine](../release.md#distribution-checks-on-the-development-machine), we placed only the executable in a temporary directory. We observed no use of shared libraries or external programs beyond those shipped with the OS during relay or shutdown.

The [MacBook Air playback test](../release.md#playback-on-a-macbook-air) used the executable built on the Mac mini without changes. The [build from source on the same MacBook Air](../benchmarks/phase-5-macbook.md#build-and-runtime-dependencies) also ran as a single file. All 81 other files it loaded were under `/usr/lib/`. We observed no fork or exec notifications after registering the monitor. Both Macs have development tools installed.

## Consequences and when to revisit

In [Phase 5](../phases/05-release.md), copy the executable to a target machine without development tools. Verify startup, actual data transfer in both directions, disconnects, and shutdown. Revisit the decision when we need TLS, authentication, support for another OS, or FFI for a required feature. Prioritize a safe implementation. If extra runtime dependencies are unavoidable, review the scope and requirements again. [Decide separately](../release.md) whether to publish the source and distribute binaries.
