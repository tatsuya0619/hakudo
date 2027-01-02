# Contributing to Hakudo

Try the relay with the [README](README.md), then check [what Hakudo supports](docs/relay.md) and [where the project stands](docs/status.md). To report a vulnerability, follow the private reporting steps in [SECURITY.md](SECURITY.md).

## Report a bug

Include the commit, operating system and version, CPU, relevant tool versions, and steps to reproduce the problem. Describe what you expected and what happened. Use test video. Remove usernames, local paths, stream destinations, and credentials before sharing logs.

## Submit a pull request

- For a major change, discuss the use case and current limitations before you start. You can open a PR directly for a small fix.
- Include tests for code changes. From the repository root, run `nix develop --no-update-lock-file -c ./scripts/check`. If you [already have the tools](docs/development.md#required-pr-and-ci-checks), run `./scripts/check` directly. CI also [decodes H.264 with FFplay](docs/development.md#verify-playback-without-a-display) on one and two simultaneous paths. It checks video alone and video with AAC on a single path over RTSP and mutually authenticated RTSPS. For [access tests](docs/protected-access.md), use temporary keys in a private directory outside the checkout. For documentation changes, try the instructions and check the links.
- Write the PR in English. Explain the goal, what changed, what you tested, what remains unverified, and where you want feedback. Include [test conditions and results](docs/benchmarks/) for performance comparisons.
- Submit only changes you have the right to contribute under the [MIT license](LICENSE). For third-party code or data, include the source, version, terms of use, and required notices.
