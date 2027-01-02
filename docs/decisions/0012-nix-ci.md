# ADR 0012. Share a Nix development environment and run checks in GitHub Actions

**Accepted on 2027-01-01 JST.** The initial target was a Mac with Apple Silicon. [ADR 0013](0013-linux-playback.md) adds Ubuntu and verifies video playback in all 3 environments.

[ADR 0017](0017-protected-access.md) adds OpenSSL to the shell and protected playback to CI.

The [Blood 0.0.30 upgrade](../benchmarks/blood-0-0-30.md) replaces the original 0.0.26 pin. See the [current build instructions](../development.md#tools-and-test-environments).

## Context

We use Blood to build the server, Go and Python to generate load and summarize results, and FFmpeg to verify the video. Maintaining separate installation steps for each developer's Mac and CI can lead to different tool versions and tests. Porting the benchmark code to another language would require us to verify comparability with historical measurements again.

## Decision

- Provide all 4 tools in the [development shell](../../flake.nix). Record input revisions and hashes in the [lock file](../../flake.lock). [blood-flake](https://github.com/davidpdrsn/blood-flake/blob/fb4ddd63a51c01b5153880e4e68868e5d8d51c13/flake.nix) installs the official Blood 0.0.26 distribution alongside its matching standard library. All 4 tools use one shared version of nixpkgs.
- In [GitHub Actions](../../.github/workflows/ci.yml), run [scripts/check](../../scripts/check) in the same shell. Check proposed changes on pull requests and the integrated result on pushes to `main`. Run [long tests](../benchmarks/phase-5-method.md) and [performance comparisons](../benchmarks/phase-5-comparison.md) separately.

## Consequences

- Nix is optional for developers. Keep the [manual setup instructions](../development.md#required-pr-and-ci-checks). We leave the OS, SDK, and Command Line Tools versions unpinned. Binaries built on different Macs can differ at the byte level.
- Hakudo's [runtime dependencies](0005-dependencies.md) stay the same. CI builds the release binary and inspects its linked libraries. [Distribution](0010-oss-distribution.md) requires a separate decision.
