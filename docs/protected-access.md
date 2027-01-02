# Publish and watch over a private LAN

[Security policy](../SECURITY.md) · [Relay limits](relay.md) · [Recovery](recovery.md) · [Design](decisions/0017-protected-access.md) · [Test results](benchmarks/phase-8.md)

Use a controlled network and synthetic H.264 video. One Hakudo process opens one TCP listener. The [default](../README.md#watch-a-test-stream) accepts unauthenticated RTSP on `127.0.0.1`. With all five access options, the same executable requires TLS and a client certificate on every incoming connection. RTSP requests, media and RTCP reports travel inside that connection.

If you [pull a stream](rtsp-pull.md), grant at least one viewer access to its local path. The outgoing connection to the source uses plaintext RTSP even with a protected listener. Use only loopback or an isolated private network for that connection.

For a quick test on one machine, run the following at the repository root in the [Nix shell](development.md#set-up-the-development-environment-with-nix). This compares 180 frames from an authenticated FFplay viewer with a direct decode. It needs no display.

```sh
./scripts/build &&
  python3 -B experiments/phase8/playback.py "$(mktemp -d)/protected"
```

## Prepare disposable identities

For an interactive test, start on one trusted machine. Use the same shell and checkout as above. The [helper](../experiments/phase8/credentials.py) creates a new private directory and a test CA, a server certificate and separate client identities valid for one day. Its two grants let the publisher send to `/live` and the viewer watch it. The extra client named `other` has no grants.

```sh
umask 077
server_ip=127.0.0.1
keys="$(mktemp -d)/keys"
python3 -B experiments/phase8/credentials.py "$keys" --ip "$server_ip"
printf 'server_ip=%s\nkeys=%s\n' "$server_ip" "$keys"
```

To use different machines, **set `server_ip` before creating the files** to the specific IPv4 address assigned to the relay on your LAN. Use an address in [RFC 1918](https://www.rfc-editor.org/rfc/rfc1918) space (`10/8`, `172.16/12`, `192.168/16`). The server certificate must contain that exact IP in its subject alternative names. Wildcards, hostnames, IPv6, public IPs and listening on every interface are unsupported. Limit inbound TCP port 8554 to the intended hosts. Avoid forwarding the port.

On a single host, open three terminals in the Nix shell. Set `server_ip` and `keys` in each to the values printed above. On separate hosts, set `server_ip` to the **same server IP** and `keys` to the local private directory on each machine. Transfer only the following files over a trusted channel.

| Host | Files |
| --- | --- |
| Relay | `server.crt`, `server.key`, `ca.crt`, `grants.txt` |
| Publisher | `publisher.crt`, `publisher.key`, `ca.crt` |
| Viewer | `viewer.crt`, `viewer.key`, `ca.crt` |

Keep `ca.key` offline. Never give it to a client or the relay. Protect private keys and the grants file from other users. Keep the test files out of the checkout, logs and issue reports. Remove your disposable files when finished.

## Start the relay

```sh
./server/hakudo --listen "$server_ip" --port 8554 \
  --tls-cert "$keys/server.crt" --tls-key "$keys/server.key" \
  --client-ca "$keys/ca.crt" --grants "$keys/grants.txt" --health-ms 1000
```

Check `event=ready` for `transport=rtsps` and the port. Supplying only some access flags, a mismatched server key or IP, an invalid grant or `--resync 1` prevents startup. If the port is busy, choose another one and use that number in both clients. Always include the exact IP and port in the URL.

## Publish

Use the FFmpeg build from the development shell. Both clients must verify the server certificate **and** its IP. Keep `-tls_verify 1` and the explicit trust file. [Client support varies by build](research/protected-access.md#client-behavior).

```sh
ffmpeg -hide_banner -re -f lavfi -i testsrc2=size=1280x720:rate=30 \
  -frames:v 2250 -an -c:v libx264 -threads 1 -preset veryfast \
  -b:v 2M -maxrate 2M -bufsize 2M -g 60 -sc_threshold 0 \
  -x264-params slices=1:open-gop=0 -f rtsp -rtsp_transport tcp \
  -tls_verify 1 -ca_file "$keys/ca.crt" \
  -cert_file "$keys/publisher.crt" -key_file "$keys/publisher.key" \
  "rtsps://$server_ip:8554/live"
```

The same grants apply to both tracks and both [video codecs](relay.md#video-formats). To send [H.264 with AAC](../README.md#publish-with-aac-audio), replace the input and encoder options above with the AAC example. Keep the TLS options, the `rtsps://` URL and the granted path `/live`. For sound, remove `-an` from the viewer command.

## Watch and check access

Start FFplay while the publisher is sending. The test signal lasts 75 seconds. A new viewer may wait for the next keyframe.

```sh
ffplay -autoexit -an -rtsp_transport tcp -tls_verify 1 \
  -ca_file "$keys/ca.crt" -cert_file "$keys/viewer.crt" -key_file "$keys/viewer.key" \
  "rtsps://$server_ip:8554/live"
```

Look for `event=health path_id=1`, increasing `frames` and a viewer on the relay. The [health guide](relay.md#monitor-frame-progress) explains how to tell a quiet publisher from one sending incomplete frames. Stop the relay with Ctrl+C after testing.

- Change just the viewer URL to `/other`. Expect RTSP `403` without a stream description, even if the path has no publisher. On one machine, try opening `/live` with the publisher's certificate and key in FFplay. You should get the same refusal.
- A missing or untrusted certificate fails before RTSP. For a trusted viewer with permission, `404` can mean the publisher has yet to start. Check the relay log and actual decoded frames. FFplay can exit successfully after a refusal.

## Set grants and revoke access

Hakudo reads four whitespace-separated fields per grant. For example, to print the two entries for the test above, run the following on the machine where you created the identities.

```sh
hakudo_cert_id() {
  openssl x509 -in "$1" -noout -sha256 -fingerprint | cut -d= -f2 | tr -d ':' | tr 'A-F' 'a-f'
}
printf '1 /live publish %s\n' "$(hakudo_cert_id "$keys/publisher.crt")"
printf '1 /live view %s\n' "$(hakudo_cert_id "$keys/viewer.crt")"
```

1. Choose a number from 1 to 2,147,483,647 for logs. Give each path one unique ID and reuse that ID for all of its grants.
2. Use the exact [stream path](relay.md#stream-names), including its leading slash. Omit trailing slashes, track suffixes and URL parameters. Names are case-sensitive. No wildcards.
3. Grant `publish` or `view`. To grant both, use two rows.
4. Use the SHA-256 fingerprint of the complete DER client certificate as 64 lowercase hexadecimal characters. Renewing the certificate changes this value even if the key is unchanged.

Supply 1 to 512 distinct grants in a regular file of at most 128 KiB. Blank lines and whole lines beginning with `#` are ignored. Keep each PEM file to a single object of at most 64 KiB. Use an unencrypted server key in an owner-only file. The server sends one leaf certificate. It trusts one client CA and requires a client leaf it issued directly. Use a dedicated test CA, appropriate server or client purposes, and synchronized clocks.

The relay reads all files once at startup. **To revoke access, stop the relay, remove the relevant grants and restart with all five options.** Replace compromised keys and certificates. Sessions end on restart. Check the new ready event and test both a permitted connection and a refusal. There is no live reload, CRL or OCSP lookup. A peer's certificate validity is checked at connection time. Restrict the network even when using TLS. Handshakes consume slots, time and memory before a client's permissions are known.
