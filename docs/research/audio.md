# RTSP audio with FFmpeg

[Phase 9 plan](../phases/09-audio.md) · [Decision](../decisions/0018-aac.md) · [Relay checks](../benchmarks/phase-9.md)

We inspected FFmpeg 9.0.2 from the [pinned development environment](../../flake.lock) on an Apple Silicon Mac on 2027-01-02 JST. A temporary listener on IPv4 loopback accepted synthetic publications. A second listener replayed the packets to an FFmpeg reader. Neither test used Hakudo. We checked the request order, clocks and packet boundaries in 14 captures and decoded frames in 13 replays. All observations below apply to those inputs.

Run the [publisher probe](../../experiments/phase9/probe.py) to see the main examples. It prints the SDP audio section, the first timestamp steps and, for AAC, the size of each access unit (AU) in the first two packets.

```sh
nix develop --no-update-lock-file -c python3 -B experiments/phase9/probe.py
```

## Negotiation

The publisher sent `OPTIONS`, `ANNOUNCE`, two `SETUP` requests, `RECORD` and `TEARDOWN`. The second `SETUP` included the Session returned by the first, as described in [RTSP 1.0 §10.4](https://www.rfc-editor.org/rfc/rfc2326.html#section-10.4). The first track used payload type 96, `streamid=0` and channels 0–1. The second used 97, `streamid=1` and channels 2–3. Reversing the two FFmpeg `-map` arguments put audio first and moved video to the second pair.

With `-allowed_media_types audio` or `-allowed_media_types video` before `-i`, the reader requested only the selected track on 0–1. The selected channel pair belongs to the connection. A relay has to look up the media type from the negotiated track. With both tracks selected, the two-second stereo replay decoded 60 pictures and 94 AAC frames. These counts held for both input orders and when we put video first in the replay SDP and remapped the packets.

## AAC

We used a 192×108 test pattern at 30 fps and a 997 Hz tone at 48 kHz. The audio encoder was `aac`, with two channels and 128 kbit/s unless noted. The SDP advertised `MPEG4-GENERIC/48000/2`, `mode=AAC-hbr` and `config=119056E500`. A 44.1 kHz mono run advertised `MPEG4-GENERIC/44100/1` and `120856E500`. The stereo reader also decoded all 94 AAC frames with the short configuration `1190`. FFmpeg's `-rtpflags latm` produced `MP4A-LATM`, a separate payload format outside this change.

This is a subset for the tested publisher. [RFC 3640 §4.1](https://www.rfc-editor.org/rfc/rfc3640.html#section-4.1) lists `streamType` and `profile-level-id` among its required media type parameters. The pinned FFmpeg muxer omitted `streamType` and sent `profile-level-id=1`. See the [accepted fields](../relay.md#aac-audio) for the exact compatibility limits.

In [AAC-hbr](https://www.rfc-editor.org/rfc/rfc3640.html#section-3.3.6), each AU header has 13 size bits and 3 index or index-delta bits. All indices and deltas were zero. The [fragmentation rules](https://www.rfc-editor.org/rfc/rfc3640.html#section-3.2.3.1) and the observed marker bits let the relay distinguish these cases.

| Input | Observed RTP payload | Relay implication |
| --- | --- | --- |
| Stereo, default packet size | The first packet carried 295, 404, 309 and 295 bytes of AAC. The next timestamp advanced by 4,096 ticks. | Count four AUs and one RTP packet. Use the first sample's timestamp. |
| Silent mono, `-af volume=0` | One packet held 33 AUs, or 704 ms at 48 kHz. | Packet arrival can trail the first sample substantially. Use a monitoring interval long enough for aggregation. |
| Stereo, `-pkt_size 300` | The first AU declared 295 bytes in both packets. They carried 284 and 11 bytes at the same timestamp. Only the second set the marker. | Require a complete, contiguous group before forwarding. |
| Stereo, `-pkt_size 256` | The same AU arrived as 240 and 55 bytes. | Bound both packet count and wire bytes. |

## Timing

The tracks had separate SSRCs and independent sequence numbers. Each sent a sender report before its first RTP packet. The 90 kHz and 48 kHz timestamps have independent starting points. [RTP §5.1](https://www.rfc-editor.org/rfc/rfc3550.html#section-5.1) and [sender reports](https://www.rfc-editor.org/rfc/rfc3550.html#section-6.4.1) explain how to relate them via a common reference clock. The relay uses the same [CNAME](https://www.rfc-editor.org/rfc/rfc3550.html#section-6.5.1) on both tracks. The reader decoded the same frame counts with reports withheld, so counts alone cannot verify synchronization. The [playback test](../../experiments/phase9/playback.py) compares decoded flashes and tones on one timeline.

## Opus

Both `-c:a libopus -ac 1` and `-c:a libopus -ac 2` advertised `opus/48000/2`. Only the stereo offer had `sprop-stereo=1`. This agrees with [RFC 7587 §7](https://www.rfc-editor.org/rfc/rfc7587.html#section-7). The packets in these two captures advanced by 960 ticks and all had the marker set. The stereo replay decoded 101 audio frames. Other durations are possible. An [Opus RTP payload](https://www.rfc-editor.org/rfc/rfc7587.html#section-4.2) carries one Opus packet and has no AAC AU headers.

A follow-up needs its own SDP validation, packet-duration and loss cases, and real mono and stereo playback checks. The current relay rejects Opus at `ANNOUNCE` and leaves the path free.
