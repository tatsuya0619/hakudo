# Security policy

## Intended environment

Use Hakudo for experiments on a trusted Mac or Linux machine that only you use. The RTSP/TCP listener binds to `127.0.0.1`. Hakudo has no authentication or encryption. Other users and applications on the same machine can publish and watch streams.

- Use test video that you could share publicly. Press Ctrl+C to stop the server when you finish.
- Avoid shared hosts. Do not expose the port through forwarding, a proxy, or a tunnel.
- There are no supported releases yet. We use the commit you tested to investigate reports.

## Report a vulnerability

Keep vulnerability details out of public issues and pull requests.

1. Sign in to GitHub and [report a vulnerability privately](https://github.com/tatsuya0619/hakudo/security/advisories/new).
2. Include the commit, operating system, CPU, impact, and minimal steps to reproduce the problem. Leave out credentials, personal information, and footage from real streams.

If you cannot use the form, use an existing private channel with a maintainer. If you have no such channel and issues are open, post only "How can I contact a maintainer privately?"

For other bugs, see the [contribution guide](CONTRIBUTING.md). To recover from a shutdown or disconnection, follow the [recovery guide](docs/recovery.md).
