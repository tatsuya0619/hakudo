# Security policy

## Intended environment

Use synthetic video and trusted machines. Hakudo is experimental and has no supported releases yet. Include the exact commit when reporting a problem.

- With no access options, the server accepts **unauthenticated, unencrypted** RTSP only on `127.0.0.1`. Any process on the host can publish or watch. Use a single-user machine and keep the port local.
- To test across a **controlled private LAN**, follow [protected access](docs/protected-access.md). Bind a specific private IPv4 address, provision a private CA, give each client its own certificate and grant only the paths and roles it needs. Require server verification on every client. A private address by itself gives no protection.
- [Pulling a stream](docs/rtsp-pull.md) with `--pulls` opens a separate plaintext connection to each configured source. The listener's TLS settings protect incoming clients only. Restrict upstream traffic to trusted sources on loopback or an isolated private network. Keep the file private and omit credentials and secret tokens. Avoid relay loops.
- Keep private keys and grants outside the repository. Keep the CA signing key offline. Replace compromised keys and restart the relay with updated grants to end existing sessions. There is no hot reload or online revocation check.
- Keep both modes away from the public internet, port forwarding and shared hosts. Restrict network access with host and network policy. The relay has finite connection and memory budgets, no per-client quotas and no protection against resource exhaustion by untrusted traffic.
- Stop the server after testing. Rebuild after an OpenSSL update because the [build](docs/development.md) links it statically.

## Report a vulnerability

Keep vulnerability details out of public issues and pull requests.

1. Sign in to GitHub and [report a vulnerability privately](https://github.com/tatsuya0619/hakudo/security/advisories/new).
2. Include the commit, operating system, CPU, impact, and minimal steps to reproduce the problem. Leave out credentials, personal information, and footage from real streams.

If you cannot use the form, use an existing private channel with a maintainer. If you have no such channel and issues are open, post only "How can I contact a maintainer privately?"

For other bugs, see the [contribution guide](CONTRIBUTING.md). To recover from a shutdown or disconnection, follow the [recovery guide](docs/recovery.md).
