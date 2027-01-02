# Pinning Blood 0.0.26 and defining distribution requirements

[Phase 1](../phases/01-research.md) · [Distribution goals](../vision.md) · [Current toolchain](../development.md#tools-and-test-environments) · [Updated notices](#blood-0030-notices)

In [ADR 0005](../decisions/0005-dependencies.md), we decided that plaintext relay on the Mac mini running macOS arm64 must require only Hakudo and standard OS facilities. Distributing one executable started as a stretch goal. [ADR 0010](../decisions/0010-oss-distribution.md) adopted it as the Mac distribution policy. Include documents such as license notices separately. For checks on the server itself, see [Phase 5 deployment and playback](../release.md#run-the-relay-locally).

On 2026-12-29, we tested a minimal `hello` program in the development environment. We moved one file and ran it. All libraries loaded at startup came with the OS. On macOS, the program still links dynamically to `libSystem`. Fully static linking is optional for distribution.

## Environment for reproduction

- We used a Mac mini with Apple Silicon, macOS 27.3.1, and Apple clang 21.0.0. For the installation managed by Nix 2.35.6, `blood --version` printed `blood 0.0.26 (#26b18274, store vintage #33f2e756)`. For source references, use the commit that the [v0.0.26 release](https://github.com/anomalyco/blood/releases/tag/v0.0.26) points to, [5e39bf1df33b6f948a10ad29dc8060682bf0233d](https://github.com/anomalyco/blood/commit/5e39bf1df33b6f948a10ad29dc8060682bf0233d).
- Development requires the Blood compiler, `std-store/` from the same distribution, and Xcode Command Line Tools. Nix is optional. The SHA-256 of the public tar archive matched the release value. We compared the local `blood` and `std-store/` with the extracted copies using `cmp` and `diff -qr` respectively. Both matched. The [distribution archive specification](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/docs/releasing.md?plain=1#L101-L121) pairs `std-store/` with a particular compiler.
- To pin the version in Nix, give [Nixpkgs `fetchurl`](https://nixos.org/manual/nixpkgs/stable/#fetchurl) the URL below and the hash of the archive itself, `hash = "sha256-0FepiXMal11o2jIqXO5Ua3Lf9aBVOumn3wvzzb4r8Cg="`. We verified the hash with `nix hash file`. Keep the extracted binary unchanged, alongside `std-store/` and `share/`. We did not build or distribute a new Nix package in this test.

To reproduce the test using only the public distribution, start on macOS arm64 with Command Line Tools installed. Use the same shell and working directory `$blood_example` for the later examples.

```sh
blood_example=$(mktemp -d "${TMPDIR:-/tmp}/blood-demo.XXXXXXXX") && (
  set -eu
  cd "$blood_example"
  url=https://github.com/anomalyco/blood/releases/download/v0.0.26/blood-0.0.26-macos-arm64.tar.gz
  curl -fsSL "$url" -o blood.tar.gz
  echo 'd057a989731a975d68da322a5cee546b72dff5a0553ae9a7df0bf3cdbe2bf028  blood.tar.gz' | shasum -a 256 -c -
  mkdir toolchain stage
  tar -xzf blood.tar.gz -C toolchain
  unset BLOOD_TOOLCHAIN BLOOD_STD_STORE BLOOD_CPU BLOOD_CC MACOSX_DEPLOYMENT_TARGET
  export PATH="$PWD/toolchain:/usr/bin:/bin" BLOOD_CACHE_DIR="$PWD/cache" BLOOD_JOBS=1
  blood --version
  blood new hello
  cd hello
  blood toolchain use 0.0.26
  blood pkg lock --offline
  blood --frozen check
  blood --frozen lint
  blood --frozen test
  blood --frozen build --release -o ../hello-arm64
  cp ../hello-arm64 ../stage/hello
  cd ../stage
  ls -A
  file hello
  otool -L hello
  otool -l hello | grep -A 5 LC_BUILD_VERSION
  env -i PATH=/usr/bin:/bin ./hello
  env -i PATH=/usr/bin:/bin DYLD_PRINT_LIBRARIES=1 ./hello
)
```

The command `blood toolchain use 0.0.26` updates `package.blood` for a single package or `workspace.blood` for a workspace. It writes `toolchain: "0.0.26"` to that file. If you add dependencies, track `package.lock` too. Use `blood pkg fetch` to fetch them and `--frozen` for verification. `.Blood` refers to the release tag that matches the compiler. Unset `BLOOD_TOOLCHAIN` during verification because it can override the pinned version. [Versions and dependencies](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/docs/guide/packages.md?plain=1#L60-L87) · [Locking and offline verification](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/docs/guide/upgrading.md?plain=1#L27-L35)

## Findings

| Check | Results and limits on the test machine |
| --- | --- |
| Development | `package.lock` listed no dependencies. The check passed, lint found 0 issues, 1 test passed, and the release build succeeded. With a separate empty cache and `BLOOD_STD_STORE=off`, the check on the same sample could not resolve `std.sys.IoError` and other symbols and exited with code 1. |
| Single binary | `stage/` contained only `hello`. The `file` command reported a Mach-O 64-bit executable arm64. With an empty environment except for the OS PATH, the program printed `hello from hello` and exited with code 0. |
| Runtime dependencies beyond the OS | The only direct dependency in `otool -L` was `/usr/lib/libSystem.B.dylib`. With `DYLD_PRINT_LIBRARIES=1`, all loaded files other than the executable were under `/usr/lib/`. We saw no Blood or Nix shared libraries. |
| Minimum OS | `LC_BUILD_VERSION` showed `minos 15.0` and `sdk 27.3`. We have yet to test on a Mac running macOS 15. |

Even with the [static archive of the standard library](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/compiler/drive/std_sysroot/archive.blood#L1-L16) and the [runtime functions referenced by the compiler](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/compiler/link/rt.blood#L11-L46), the [runtime calls the OS libc](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/rt/libc.blood#L1-L8). As [Apple's dynamic library documentation](https://developer.apple.com/library/archive/documentation/DeveloperTools/Conceptual/DynamicLibraries/100-Articles/OverviewOfDynamicLibraries.html) explains, a program can load more libraries after startup. The `env -i` option leaves file access unrestricted. In Phase 5, copy only the distribution files to a machine without development tools. Check dynamic loads and the need for configuration files or child processes during startup, actual relay, abnormal disconnection, and shutdown.

### Checking the prototype that sends and receives data

We also ran the following commands for the [Phase 1 prototype](blood.md) at the repository root in the same environment.

```sh
(
  set -eu
  cd experiments/phase1
  unset BLOOD_TOOLCHAIN BLOOD_STD_STORE BLOOD_CPU BLOOD_CC MACOSX_DEPLOYMENT_TARGET
  stage=$(mktemp -d)
  blood --frozen build --release -o "$stage/probe"
  cd "$stage"
  ls -A
  file ./probe
  otool -L ./probe
  otool -l ./probe | grep -A 5 LC_BUILD_VERSION
  env -i PATH=/usr/bin:/bin BLOOD_THREADS=2 DYLD_PRINT_LIBRARIES=1 ./probe
)
```

The destination contained only the arm64 `probe`. Its direct dependency was `/usr/lib/libSystem.B.dylib`, and all other files loaded were under `/usr/lib/`. The minimum OS and SDK matched `hello`. The TCP, UDP, shared queue, and child process checks passed. Only the child process test explicitly runs `/bin/cat`, which ships with the OS. This executable calls neither FFmpeg nor MediaMTX.

## Other operating systems, CPU architectures, and static linking

Distinguish [official development platforms](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/README.md?plain=1#L54-L63) from [supported output targets](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/docs/targets.md?plain=1#L7-L20). The compiler ships for macOS 15 or later on arm64, Linux on x86-64 and arm64, and experimentally for Windows 10/11 on x86-64. The Linux compiler requires glibc 2.27 or later and Clang 16 or later. Generated programs also depend on the target libc and may have different minimum requirements. The [default CPU](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/docs/blood-defaults.md?plain=1#L53-L72) is Apple M1 on macOS arm64, x86-64-v3 on x86-64, and Armv8.2-A with dot product and LSE support on Linux arm64. For older CPUs, rebuild with `BLOOD_CPU=generic` and test on the target machine.

In the first example above, just before `cd ../stage`, we ran `blood --frozen build --release --target <target> -o <output>`. We compared the results with the [cross-compilation prerequisites](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/docs/targets.md?plain=1#L39-L47).

| Target | Observation on the Mac mini |
| --- | --- |
| `x86_64-apple-darwin` | The build produced a Mach-O x86_64 executable with the same direct dependency on `libSystem`. We have yet to run it on an Intel Mac. Upstream supports cross-compilation only and excludes this target from CI. |
| `x86_64-unknown-linux-gnu` | Adding `--emit ir` produced LLVM IR for the target triple. When linking an executable, Apple's `ld` rejected the Linux flags. Retest with a Linux linker and sysroot. |
| `x86_64-unknown-linux-musl` | The [linker code](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/compiler/drive_core/toolchain/link_exec.blood#L133-L165) passes `-static` for an executable. The build failed locally because the musl startup objects and static libc were missing. We could not produce a static executable at this stage. See the [follow-up test on Ubuntu](#follow-up-test-of-static-linking-on-ubuntu). |

Blood does not support `blood build --static`. The `--emit staticlib` option produces an [archive of objects callable from C](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/compiler/drive_core/link_policy.blood#L64-L91). In the following macOS arm64 example, `file` reported `current ar archive` and the C program exited with code 0. The final executable still required `libSystem`.

```sh
(
  set -eu
  cd "$blood_example"
  unset BLOOD_TOOLCHAIN BLOOD_STD_STORE BLOOD_CPU BLOOD_CC MACOSX_DEPLOYMENT_TARGET
  export PATH="$PWD/toolchain:/usr/bin:/bin" BLOOD_CACHE_DIR="$PWD/cache" BLOOD_JOBS=1
  mkdir plusone
  cd plusone
  printf '%s\n' 'Package { name: "plusone", toolchain: "0.0.26", ffi: Ffi { symbols: ["plus_one"] } }' > package.blood
  printf '%s\n' 'namespace plusone' '@export("plus_one") pub fn plus_one(x: i32) -> i32 { x + 1 }' > plusone.blood
  blood pkg lock --offline
  blood --frozen build plusone --release --emit staticlib -o libplusone.a
  file libplusone.a
  printf '%s\n' '#include <stdint.h>' 'extern int32_t plus_one(int32_t);' \
    'int main(void) { return plus_one(41) == 42 ? 0 : 1; }' > call.c
  clang call.c libplusone.a -o call
  otool -L call
  ./call
)
```

### Follow-up test of static linking on Ubuntu

On 2027-01-02 JST, we tested the [static Hakudo build](../development.md#build-a-static-linux-executable) in an Ubuntu 24.04 arm64 container. We used Blood 0.0.26 with the `aarch64-unknown-linux-musl` target and set `BLOOD_MUSL_SYSROOT` to musl 1.2.6 from the [pinned nixpkgs](../../flake.lock). Building and starting the server also worked without Nix using Ubuntu's `musl-dev` 1.2.4-2.

- With musl from Nix, `readelf` showed no dynamic loader or shared library requirements. The standard build required `/lib/ld-linux-aarch64.so.1` and `libc.so.6`.
- In an Ubuntu container where `/lib` points to `/usr/lib`, we mounted an empty tmpfs over `/usr` and supplied only the executable. The standard build failed to start. An RTSP `OPTIONS` request from the same network namespace received `200 OK` from the static build.
- In a regular Ubuntu environment, the static build passed 25 [TCP tests](../../experiments/phase3/test_relay.py). We excluded 4 macOS-only tests. The [video test](../../experiments/phase3/playback.py) used FFmpeg and FFplay 9.0.2. Both viewers decoded 180 frames that matched the direct decode.

## When to add relay dependencies

| Option | Safety, maintenance, and distribution | Performance checks still to run |
| --- | --- | --- |
| Relay with standard Blood features | The standard library provides [TCP and UDP](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/net.blood#L1-L11), [kqueue and epoll](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/poll.blood#L1-L13), [tasks](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/tasks.blood#L1-L4), and [child processes](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/process.blood#L1-L10). These reduce the need for custom FFI in the application. We found no RTSP or RTP package in the [official package list](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/README.md?plain=1#L45-L56). We must verify parsing, limits, and error handling for the supported subset ourselves. | For nonblocking sends, use an [API that reports partial write counts](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/net.blood#L92-L103). Check queued bytes, copy counts, and the effect of slow viewers. |
| Include a C library | Consider this for OS-specific features or an audited implementation. Static linking requires rebuilding and redistributing the executable for updates. Shared libraries outside the OS count as runtime dependencies even if bundled. Manage ABI compatibility and load paths. | Measure FFI call frequency, buffer conversions, and increases in CPU usage and latency due to encryption. |
| Terminate TLS in front of the relay | Run a separate service such as a TCP proxy that can carry RTSP unchanged. Manage certificates and private keys. Making this service mandatory adds a required program to the system. TLS on that TCP connection cannot protect UDP on a separate path. | Compare latency, memory, and CPU usage including the extra communication and buffering. |

For H.264 forwarding without re-encoding, use FFmpeg and FFplay as test endpoints. The design assumes no need to run them from the relay or link codec libraries. When adding FFI, limit [declarations and permissions](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/docs/guide/ffi.md?plain=1#L1-L18). Decide who owns the data while C holds a reference and when to release it. Code authorized through `allow_ffi` runs with the process's privileges.

### If TLS or authentication is required

The [upstream security guidance](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/.github/SECURITY.md?plain=1#L25-L40) documents known gaps in ownership checks. It explicitly advises against production use of unaudited components including `std.crypto`, `pkg/tls`, and `pkg/jwt`. The [TLS package](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/tls/README.md?plain=1#L3-L14) adds no C dependencies but [supports only TLS 1.3 and lacks features such as client certificate authentication](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/tls/README.md?plain=1#L40-L41). The [OpenSSL variant](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/tls/openssl/README.md?plain=1#L3-L19) runs only on Linux, links dynamically to `libssl` and `libcrypto`, and is a [TLS 1.3 client only](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/tls/openssl/README.md?plain=1#L51-L56). It cannot run as a macOS server.

Restrict unauthenticated tests to loopback on a trusted machine. If external access becomes necessary, consider an audited TLS implementation or termination in front of the relay. Decide separately on authentication for publishing and viewing, per-path authorization, key management, and how to deny access on failure. If we cannot meet the safety requirements or avoid extra runtime dependencies, revisit the scope, distribution requirements, and continued use of Blood.

## Checks before redistribution

- Blood's [MIT license](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/LICENSE) requires the copyright and permission notices in copies or substantial portions. Check the standard library and runtime code included in the distributed executable and include applicable notices in the package. Consider embedding the notices in the executable and providing a way to display them.
- The [third-party notices](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/THIRD-PARTY-NOTICES.md) also cover code and data used in parts of the standard library. For example, the [Unicode License V3](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/UNICODE-LICENSE.txt#L13-L22) specifies notices for copies of covered data or related documentation. All 3 documents matched between the public distribution and the relevant commit. Check which notices apply to the files ultimately included and to each form of distribution. If we bundle [OpenSSL 3](https://openssl-library.org/source/license/index.html) in the future, check the Apache License 2.0 terms separately.
- Consider the results on target systems when deciding whether to distribute. Blood [provides fixes only for the latest release and the development version](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/.github/SECURITY.md?plain=1#L14). Reassess the safety of the pinned version and verify the prototype, dependencies, and linkage again when updating.

## Notices checked in Phase 5

On 2026-12-31 JST, we compared files at the root of the Blood 0.0.26 macOS arm64 archive above with the files at the commit referenced by the release. The SHA-256 values matched for all 3 documents. To check them, run `shasum -a 256 LICENSE THIRD-PARTY-NOTICES.md UNICODE-LICENSE.txt` in the extracted directory.

| Document | Contents | SHA-256 |
| --- | --- | --- |
| [LICENSE](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/LICENSE) | Blood's MIT license and attribution to Anomaly | `b1fe69afe2f6fe0884efc8936dab69bbdf3a319b3828a965ee1304fbd6a60021` |
| [THIRD-PARTY-NOTICES.md](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/THIRD-PARTY-NOTICES.md) | Sources, affected files, and terms for code and data used in the standard library and elsewhere | `0920dac6e3c806e9d752e8ce3a78fa1b67db77ad0dd921880f85cd349963d9d5` |
| [UNICODE-LICENSE.txt](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/UNICODE-LICENSE.txt) | Unicode License V3 and attribution to Unicode, Inc. | `e7a93b009565cfce55919a381437ac4db883e9da2126fa28b91d12732bc53d96` |

The [server](../../server/package.blood) enables FFI for `std.os.Libc`. The [lock file](../../server/package.lock) has an empty `deps` list. [RTSP handling](../../server/rtsp.blood) also uses `std.text`. Running `nm -Uj server/hakudo` on the [release build after the rename](../release.md#checks-after-the-hakudo-rename) showed only 2 definitions, `__mh_execute_header` and `_main`. Even together with dynamic linkage information, these symbols cannot identify which individual standard library source or data files the executable includes.

For distribution, match the compiler and standard library versions. Trace included code and data through the build artifacts and source. Determine which notices apply under the [MIT terms](https://opensource.org/license/mit), the [Unicode terms](https://unicode.org/license.txt), and the conditions for each file. The third-party notices may include entries that apply only to the compiler. We expect to exclude development and test tools from the package. Review their terms again if we bundle them. Hakudo uses the [MIT license](../../LICENSE). The [proposed release procedure](../release.md#decisions-before-distribution) leaves the final binary notices, signing, and distribution decisions open.

## Blood 0.0.30 notices

On 2027-01-02 JST we compared the [macOS arm64 archive](https://github.com/anomalyco/blood/releases/tag/v0.0.30) with [the release commit](https://github.com/anomalyco/blood/commit/c28f09053cb2fdabfd3bd6ee6aa8222ad3614309). All three notice files matched byte for byte. The archive also matched the [manual download hash](../development.md#install-blood-manually). Its compiler and standard library matched the copies in the Nix shell.

[LICENSE](https://github.com/anomalyco/blood/blob/c28f09053cb2fdabfd3bd6ee6aa8222ad3614309/LICENSE) and [UNICODE-LICENSE.txt](https://github.com/anomalyco/blood/blob/c28f09053cb2fdabfd3bd6ee6aa8222ad3614309/UNICODE-LICENSE.txt) retain the 0.0.26 hashes above. [THIRD-PARTY-NOTICES.md](https://github.com/anomalyco/blood/blob/c28f09053cb2fdabfd3bd6ee6aa8222ad3614309/THIRD-PARTY-NOTICES.md) now covers Unicode normalization tables and additional Wayland protocols. Its SHA-256 is `0be1dcd249c70068ec305d9ce9412d53a1934e66acb0cf0da09eec11f6a68f50`. Before distributing a build, check which components it includes and use the notices from that toolchain.
