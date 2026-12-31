"""A real speech recogniser on this machine, free and offline, in place of the scripted one. A process of its own.

It is given the microphone's sound as it arrives and answers what a recogniser would: someone started, the words so far, the final words. Which
sound is speech: Silero VAD; which words: Parakeet TDT 0.6b v2. Neither is the recogniser production uses, so their mistakes
aren't its mistakes. Usage: ears.py PORT MODEL_DIR
"""
from __future__ import annotations

import json
import sys
import threading
import time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np
import sherpa_onnx

RATE, MODEL = 16_000, sys.argv[2].rstrip("/")
END_S, BEFORE_S, SO_FAR_S = 0.5, 0.3, 0.8  # Silence that ends a turn; sound kept from before speech was noticed; how often the words so far are given.
words = sherpa_onnx.OfflineRecognizer.from_transducer(
    encoder=f"{MODEL}/encoder.int8.onnx", decoder=f"{MODEL}/decoder.int8.onnx", joiner=f"{MODEL}/joiner.int8.onnx", tokens=f"{MODEL}/tokens.txt",
    num_threads=2, model_type="nemo_transducer")
ONE = threading.Lock()


def transcribe(wave: np.ndarray) -> str:
    with ONE:
        stream = words.create_stream()
        stream.accept_waveform(RATE, np.concatenate([wave, np.zeros(RATE // 5, dtype="float32")]))
        words.decode_stream(stream)
        return stream.result.text.strip()


class Ear:
    def __init__(self) -> None:
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = f"{MODEL}/silero_vad.onnx"
        config.silero_vad.min_silence_duration, config.silero_vad.min_speech_duration, config.sample_rate = END_S, 0.15, RATE
        self.vad, self.sound, self.talking, self.told = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60), np.zeros(0, "float32"), False, 0

    def hear(self, pcm: bytes) -> list[list]:
        wave, out = np.frombuffer(pcm, "<i2").astype("float32") / 32768, []
        self.vad.accept_waveform(wave)
        while not self.vad.empty():
            self.vad.pop()
        self.sound = np.concatenate([self.sound, wave])
        speech = self.vad.is_speech_detected()
        if speech and not self.talking:
            self.talking, self.told = True, len(self.sound)
            out.append(["start", "", 0])
        elif self.talking and not speech:
            began = time.time()
            said, self.talking = transcribe(self.sound), False
            out.append(["final", said, round(time.time() - began, 3)])
        elif speech and len(self.sound) - self.told > SO_FAR_S * RATE:
            self.told, began = len(self.sound), time.time()
            out.append(["interim", transcribe(self.sound), round(time.time() - began, 3)])
        if not self.talking:
            self.sound = self.sound[-int(BEFORE_S * RATE):]
        return out


EARS: dict[str, Ear] = defaultdict(Ear)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):  # noqa: N802
        url, body = urlparse(self.path), self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if url.path == "/words":  # One whole recording.
            answer = {"text": transcribe(np.frombuffer(body, "<i2").astype("float32") / 32768)}
        else:
            answer = {"events": EARS[parse_qs(url.query)["session"][0]].hear(body)}
        raw = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
