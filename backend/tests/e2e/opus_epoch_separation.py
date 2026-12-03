"""Synthetic matched libopus experiment; no RTC, provider, or microphone."""
import ctypes as C
import ctypes.util
import hashlib
import json
import math
import sys
import time

RATE, FRAMES = 48000, 960
Mono = C.c_float * FRAMES


class Codec:
    def __init__(self):
        self.lib = C.CDLL(ctypes.util.find_library("opus") or "libopus.so.0")
        for name, ret, args in [
            ("opus_encoder_create", C.c_void_p, [C.c_int, C.c_int, C.c_int, C.POINTER(C.c_int)]),
            ("opus_decoder_create", C.c_void_p, [C.c_int, C.c_int, C.POINTER(C.c_int)]),
            ("opus_encode_float", C.c_int, [C.c_void_p, C.POINTER(C.c_float), C.c_int, C.c_void_p, C.c_int]),
            ("opus_decode_float", C.c_int, [C.c_void_p, C.c_char_p, C.c_int, C.POINTER(C.c_float), C.c_int, C.c_int]),
            ("opus_encoder_destroy", None, [C.c_void_p]),
            ("opus_decoder_destroy", None, [C.c_void_p]),
            ("opus_get_version_string", C.c_char_p, []),
        ]:
            fn = getattr(self.lib, name)
            fn.argtypes, fn.restype = args, ret

    def create(self, kind):
        status = C.c_int()
        args = (RATE, 1, 2049, C.byref(status)) if kind == "encoder" else (RATE, 1, C.byref(status))
        ptr = getattr(self.lib, f"opus_{kind}_create")(*args)
        if status.value or not ptr:
            raise RuntimeError(f"{kind} initialization failed: {status.value}")
        return ptr

    def encode(self, freq, count, phase):
        enc = self.create("encoder")
        try:
            packets = []
            for seq in range(count):
                x = Mono(*(.10 * math.sin(2 * math.pi * freq * (seq * FRAMES + k) / RATE + phase)
                            for k in range(FRAMES)))
                data = C.create_string_buffer(2048)
                size = self.lib.opus_encode_float(enc, x, FRAMES, data, len(data))
                if size <= 0:
                    raise RuntimeError(f"Opus encode: {size}")
                packets.append(data.raw[:size])
            return packets
        finally:
            self.lib.opus_encoder_destroy(enc)

    def decode(self, dec, packet):
        x = Mono()
        size = self.lib.opus_decode_float(dec, packet, len(packet), x, FRAMES, 0)
        if size != FRAMES:
            raise RuntimeError(f"Unexpected decoded length: {size}")
        return x


def energy(samples, hz):
    coeffs = [math.sin(math.pi * i / (len(samples) - 1)) ** 2 for i in range(len(samples))]
    z = sum(x * w * complex(math.cos(2 * math.pi * hz * i / RATE),
                            math.sin(2 * math.pi * hz * i / RATE))
            for i, (x, w) in enumerate(zip(samples, coeffs)))
    return 2 * abs(z) / sum(coeffs)


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def arm(codec, old, new, *, isolated, lost):
    trusted = {(g, seq): digest(payload) for g, packets in [(1, old), (2, new)]
               for seq, payload in enumerate(packets)}
    generation, last = 1, -1
    dec = codec.create("decoder")
    held = None
    neutral = None
    rejected = []
    decode_invocations = 0

    def admit(g, seq, payload):
        nonlocal last, decode_invocations
        if g != generation:
            rejected.append("wrong_epoch")
            return None
        if trusted.get((g, seq)) != digest(payload):
            rejected.append("unbound_payload")
            return None
        if seq <= last:
            rejected.append("duplicate_or_late")
            return None
        decode_invocations += 1
        x = codec.decode(dec, payload)
        last = seq
        return g, seq, x

    def render(token, seq):
        if token is None or token[:2] != (generation, seq):
            return None
        return token[2]

    try:
        for seq, payload in enumerate(old):
            held = admit(1, seq, payload)
        start = time.perf_counter_ns()
        if isolated:
            fresh = codec.create("decoder")
            codec.lib.opus_decoder_destroy(dec)
            dec = fresh
        transition_us = (time.perf_counter_ns() - start) / 1000
        generation, last = 2, -1
        neutral = codec.create("decoder")
        neutral_mismatched_packets = 0
        pcm = []
        for seq, payload in enumerate(new):
            if seq == 2:
                if (render(held, seq) is not None or admit(1, seq, old[seq]) is not None or
                        admit(2, seq, old[seq]) is not None or admit(2, seq - 1, new[seq - 1]) is not None):
                    raise RuntimeError("retired, unbound or duplicate input crossed receiver fence")
            if seq == lost:
                # Reserve the absent media slot; no unbound PLC or FEC output.
                pcm.extend([0.0] * FRAMES)
                continue
            live = render(admit(2, seq, payload), seq)
            if live is None:
                raise RuntimeError("verified replacement packet missing")
            neutral_mismatched_packets += list(live) != list(codec.decode(neutral, payload))
            pcm.extend(live)
            if lost is not None and seq == lost + 1 and admit(2, lost, new[lost]) is not None:
                raise RuntimeError("expired packet reached decoder")
        windows = [(energy(pcm[k:k+240], 1100), energy(pcm[k:k+240], 1700))
                   for k in range(0, len(pcm), 240)]
        next_bins = [i for i, (old_amp, new_amp) in enumerate(windows)
                     if new_amp > .015 and new_amp > 2 * old_amp]
        if len(next_bins) < 2:
            raise RuntimeError("missing replacement tone")
        if decode_invocations != len(old) + len(new) - int(lost is not None):
            raise RuntimeError("decode count failed to reconcile")
        return {
            "first_tone_ms": next_bins[0] * 5,
            "second_tone_gap_ms": max(b - a - 1 for a, b in zip(next_bins, next_bins[1:])) * 5,
            "old_over_threshold_bins": sum(a > .005 for a, _ in windows),
            "old_peak": max(a for a, _ in windows),
            "transition_setup_us": transition_us,
            "decoder_invocations": decode_invocations,
            "rejected": rejected,
            "neutral_mismatched_packets": neutral_mismatched_packets,
        }
    finally:
        if neutral:
            codec.lib.opus_decoder_destroy(neutral)
        codec.lib.opus_decoder_destroy(dec)


def experiment():
    codec = Codec()
    trials = []
    for i in range(20):
        old = codec.encode(1100, 15, i * math.pi / 10)
        new = codec.encode(1700, 24, (7 * i % 20) * math.pi / 10)
        for condition, lost in [("no_loss", None), ("loss_5", 5)]:
            modes = [False, True] if i % 2 == 0 else [True, False]
            pair = {("isolated" if x else "shared"): arm(codec, old, new, isolated=x, lost=lost)
                    for x in modes}
            trials.append({"repeat": i + 1, "condition": condition, "arms": pair,
                           "payloads": [list(map(digest, packets)) for packets in (old, new)]})
    return {"synthetic": True, "promotion_eligible": False,
            "codec": codec.lib.opus_get_version_string().decode(), "pairs": trials}


if __name__ == "__main__":
    with open(sys.argv[1], "w", encoding="utf-8") as output:
        json.dump(experiment(), output, indent=2)
        output.write("\n")
