# Isolated Opus decoder epochs

Purpose: test whether audio from an old synthetic reply can change the PCM
decoded from sender-proven replacement packets even when every stale packet
and held decoded buffer is blocked. This does not modify the receiver, any
production code, the native fixture gates, or provider integrations.

Run with a locally installed libopus (measured with version 1.5.2):

```sh
python backend/tests/e2e/opus_epoch_separation.py /tmp/opus-epoch-pairs.json
python -m unittest discover -s backend/tests/e2e -p 'test_opus_epoch_separation.py' -v
```

20 paired phase variations each for intact delivery and a missing 20 ms
replacement packet. The old and replacement fixtures have separate real
encoders. Each pair uses identical packets and gates at ingress and render,
with arm order alternating. Shared control carries old decoder state across the
cut; isolated creates a fresh decoder. Both compare each accepted PCM packet
to a separate fresh decoder never fed old packets. Missing media consumes its
original 20 ms slot with zeros; neither arm invokes PLC or FEC for it. The min
identity assumption here is a trusted local sender ledger keyed by generation,
sequence and payload digest. This is a fixture, not network authentication.

| Metric | Shared | Isolated |
| --- | ---: | ---: |
| Accepted replacement packets differing from neutral decode (940 total/arm) | 636 | 0 |
| Maximum 1100 Hz coefficient in a replacement 5 ms analysis window | .09126 | .00915 |
| Replacement first tone, p95 media-slot time, both conditions | 5 ms | 5 ms |
| Interior replacement missing-tone p95, intact | 0 ms | 0 ms |
| Interior replacement missing-tone p95, dropped slot | 20 ms | 20 ms |

Delayed old packets, relabelled old payloads, duplicate packets, late expired
packets and a held old decoded buffer were blocked in both arms. The isolated
arm's residual 1100 Hz coefficient is identical to the neutral baseline and
cannot be ascribed to decoder carryover. This justifies testing isolation
without relaxing any arbitrary-tone threshold, not a bypass or promotion.

Next: test the paired browser RTC path only after generation-to-receiver
identity can be established independently at delivery and rendered output.
Receiver internals may perform resampling, codec concealment or their own
jitter buffering. This offline experiment makes no claim about that path,
the end-to-end 300 ms p95 gate, real-provider behavior, or acoustic output.
