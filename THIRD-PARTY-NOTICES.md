# Third-party software and test data

Hakudo uses the [MIT license](LICENSE). This page lists the tools and data we used to verify the source. The repository contains no executables for these tools.

## Source and test records

- We build with **[Blood 0.0.30](https://github.com/anomalyco/blood/releases/tag/v0.0.30)**. The [server](server/package.lock) and [prototype](experiments/phase1/package.lock) have no external package dependencies. Both builds need the standard library from the same Blood distribution.
- We used **[FFmpeg and FFplay](https://ffmpeg.org/)** with **[x264](https://www.videolan.org/developers/x264.html)** to publish and decode video. FFmpeg's `testsrc2` generates the [load test input](experiments/phase2/fixture.py). The [SDP tests](server/sdp_tests.blood) and [connection tests](experiments/phase3/wire.py) include examples of the wire format. The [decoder tests](experiments/phase5/decoder_test.go) include a 16 × 16 black image encoded with libx264.
- We compare performance with **[MediaMTX v1.23.0](https://github.com/bluenviron/mediamtx/blob/v1.23.0/LICENSE)**. The [CPU profiles](docs/benchmarks/phase-2-profile.txt) include function names and aggregate measurements from those runs.
- The load tests, playback checks, and analysis tools use the [Go](https://go.dev/) and [Python](https://www.python.org/) standard libraries. The server runs without these tools.
- The [RTP jitter calculation](server/rtp.blood) follows [RFC 3550 Appendix A.8](https://www.rfc-editor.org/rfc/rfc3550.html#appendix-A.8).

## Distributing executables

The executable can contain code and data from the Blood standard library and runtime. A list of dynamic dependencies alone cannot identify all of these components. Check what the specific build includes, review the terms for each component, and supply the required notices.

The server statically links **[OpenSSL 3.5.9](https://github.com/openssl/openssl/tree/openssl-3.5.9)** from the pinned [development environment](flake.nix). When distributing an executable, include the matching [Apache License 2.0](https://github.com/openssl/openssl/blob/openssl-3.5.9/LICENSE.txt) and check the upstream notices and attribution requirements for the exact source and build. The source checkout contains the [interface to OpenSSL](server/tls.c). The build stages the headers and archives temporarily.

The [static Linux build](docs/development.md#build-a-static-linux-executable) includes code from [musl](https://www.musl-libc.org/). The `COPYRIGHT` file in the [musl 1.2.6 source used by Nix](https://musl.libc.org/releases/musl-1.2.6.tar.gz) contains the MIT license and credits for individual components. Before distribution, check the notices for the version you built. Check the terms for any compiler runtime and startup code in the executable as well.

For Blood 0.0.30, we reviewed [LICENSE](https://github.com/anomalyco/blood/blob/c28f09053cb2fdabfd3bd6ee6aa8222ad3614309/LICENSE), [THIRD-PARTY-NOTICES.md](https://github.com/anomalyco/blood/blob/c28f09053cb2fdabfd3bd6ee6aa8222ad3614309/THIRD-PARTY-NOTICES.md), and [UNICODE-LICENSE.txt](https://github.com/anomalyco/blood/blob/c28f09053cb2fdabfd3bd6ee6aa8222ad3614309/UNICODE-LICENSE.txt). See the [notice comparison](docs/research/distribution.md#blood-0030-notices) and the [Mac distribution plan](docs/release.md#decisions-before-distribution).
