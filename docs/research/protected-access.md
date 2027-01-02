# Testing protected RTSP connections

[Phase 8 plan](../phases/08-protected-access.md) · [Dependency policy](../decisions/0005-dependencies.md) · [Decision](../decisions/0017-protected-access.md) · [Integrated checks](../benchmarks/phase-8.md)

On 2027-01-02 JST we checked two questions before changing the listener. Can the existing clients send RTSP requests over mutually authenticated TLS? Can a Blood executable include a TLS implementation on the platforms we test? Both probes ran separately from the relay.

## Client behavior

We used the [pinned development environment](../../flake.lock) on an Apple Silicon Mac and in an Ubuntu 24.04 arm64 container. Both FFmpeg and FFplay 9.0.2 list TLS options under RTSP. Check the [FFmpeg protocol documentation](https://ffmpeg.org/ffmpeg-protocols.html#rtsp) and the actual build. Other distributions can use different TLS backends.

```sh
ffmpeg -hide_banner -h muxer=rtsp
ffmpeg -hide_banner -h demuxer=rtsp
ffplay -hide_banner -h full 2>&1 | grep -E 'ca_file|cert_file|key_file|tls_verify'
```

A temporary Python TLS server on IPv4 loopback required a test client certificate. The server answered `OPTIONS` and returned RTSP 403 to the next method. Both clients used `rtsps://127.0.0.1:<port>/live`, TCP interleaving, `-tls_verify 1`, an explicit trust file and separate client certificate and key files. Each client ran once per condition on each platform.

| Condition | FFmpeg publisher | FFplay viewer |
| --- | --- | --- |
| Both sides trusted, matching IP address | TLS 1.3, then `OPTIONS` and `ANNOUNCE` | TLS 1.3, then `OPTIONS` and `DESCRIBE` |
| No client certificate | No RTSP request | No RTSP request |
| Server certificate for a different name | No RTSP request | No RTSP request |
| Client trusts a different issuer | No RTSP request | No RTSP request |

FFplay returned exit status 0 even on refusal. To verify client behavior, check the requests observed by the server and the frames decoded by the viewer. A completed server handshake alone cannot confirm that a client accepted the server identity.

## Build probes

We used Blood 0.0.30 with a small C adapter. The program created and freed an `SSL_CTX`, selected TLS 1.3 as the minimum version and [required a peer certificate](https://docs.openssl.org/3.5/man3/SSL_CTX_set_verify/). We inspected the executable with `otool -L` on macOS and `file` and `readelf -d` on Ubuntu 24.04 arm64 in a local container.

| Library and source | Result |
| --- | --- |
| AWS-LC 5.19.0-1 archives listed in Blood's [tls.awslc manifest](https://github.com/anomalyco/blood/blob/v0.0.30/pkg/tls/awslc/package.blood) | The program ran on macOS arm64 and Linux arm64 with glibc. Blood had no musl archive for that target. Trying the Linux arm64 archive with musl left glibc symbols such as `__memcpy_chk` unresolved. |
| OpenSSL 3.5.9 from the pinned Nixpkgs, with static libraries built for each target | The program ran on Apple Silicon with only `libSystem` linked dynamically. The Linux arm64 musl executable ran with no dynamic section. |

Blood rejects symbolic links inside the package. We copied the OpenSSL headers and static libraries into a temporary build directory. The musl C compiler needed development headers in addition to the runtime library used by the local relay.

These checks cover client negotiation and native linking. They do not establish video delivery, bound memory use during a handshake or prove reachability across a physical network.
