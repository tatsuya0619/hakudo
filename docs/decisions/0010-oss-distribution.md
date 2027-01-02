# ADR 0010. Adopt the MIT license and distribute a single binary

**Policy agreed on 2027-01-01 JST** · Updates the [distribution goal in ADR 0005](0005-dependencies.md) · [Checks before publication and distribution](../release.md)

[ADR 0017](0017-protected-access.md) keeps a single executable and adds OpenSSL to the notice review.

[ADR 0011](0011-hakudo.md) updated the product and executable names. The license and distribution policy remain unchanged.

## Context

We want people outside the development team to be able to read the source and try the relay early. We verified that the server ran on a [Mac mini and a MacBook Air](../release.md#macbook-air-source-build-and-short-comparison) with only the executable in place. We still need to test starting a Mac build obtained from an external source on a machine without development tools.

## Decision and rationale

1. Use the [MIT license](../../LICENSE) for Hakudo. It allows use, modification, commercial use, and redistribution without requiring publication of source code for derivative works. Retain the copyright and permission notices in copies or substantial portions. Check the [applicable terms](../../THIRD-PARTY-NOTICES.md) for third-party code and data.
2. First, make the project usable from source. Publishing the source requires neither a release tag nor distribution of prebuilt files. The owner decides separately whether to publish the source and whether to release v0.1.0.
3. On Mac, require only one executable, `hakudo`, to start the relay. Require no configuration file or additional runtime. Allow dynamic linking to `libSystem`, which ships with macOS. Include usage instructions, the license, and notices. Exclude development, playback, and comparison tools from the package.

## Alternatives and consequences

- The [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) includes an explicit patent grant. MIT has no equivalent express provision. We favored short terms that users can understand.
- [GPLv3](https://choosealicense.com/licenses/gpl-3.0/) includes conditions that make source code available when distributing modified versions. We want projects that incorporate Hakudo to retain flexibility in their choice of license.
- Shipping only the executable risks omitting usage instructions or required notices. The [distribution procedure](../release.md#decisions-before-distribution) describes the option of bundling the binary and documents in an archive. Signing, notarization, distribution channels, and costs remain undecided.

If safety or fault isolation requires additional executables or libraries, revisit this decision together with the [dependency requirements](0005-dependencies.md#consequences-and-when-to-revisit).
