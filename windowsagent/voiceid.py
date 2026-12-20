"""Voice ID (0.9, OpenUltron idea): the wake word only counts when it is HIS voice.
A WeSpeaker ResNet34 model (ONNX, run with onnxruntime on the CPU, ~0.1 s per check on an i5)
turns a short recording into a 256-number "voice print". Setup records him three times and keeps
the average print, encrypted with DPAPI. Each wake word is compared with it (cosine similarity).

Features are Kaldi-style 80-bin log-mel filterbanks, the input WeSpeaker was trained on; this file
computes them with numpy so no extra audio library is needed."""
from __future__ import annotations

import json
import math
import wave
from pathlib import Path

SR = 16000
STRICTNESS = {"normal": 0.42, "strict": 0.55}  # cosine; Windows CI 20 Dec: same voice 0.72-0.85 (wake word 0.72), other voices 0.10-0.32
MIN_SECONDS = 0.35  # "hi rovy" is ~0.6-0.9 s; SAPI cuts the clip tight


def _np():
    import numpy as np  # from the extras folder
    return np


# ------------------------------------------------------------------ Kaldi fbank (numpy)

def _mel(f):
    np = _np()
    return 1127.0 * np.log(1.0 + np.asarray(f, dtype=np.float64) / 700.0)


_BANKS = {}


def mel_banks(num_bins: int = 80, n_fft: int = 512, sr: int = SR, low: float = 20.0, high: float = 0.0):
    np = _np()
    key = (num_bins, n_fft, sr, low, high)
    if key in _BANKS:
        return _BANKS[key]
    high = high if high > 0 else sr / 2 + high
    half = n_fft // 2
    width = sr / n_fft
    lo_m, hi_m = _mel(low), _mel(high)
    delta = (hi_m - lo_m) / (num_bins + 1)
    m = _mel(width * np.arange(half))
    w = np.zeros((num_bins, half), dtype=np.float64)
    for i in range(num_bins):
        left, center, right = lo_m + i * delta, lo_m + (i + 1) * delta, lo_m + (i + 2) * delta
        up = (m - left) / (center - left)
        down = (right - m) / (right - center)
        w[i] = np.where((m > left) & (m < right), np.where(m <= center, up, down), 0.0)
    _BANKS[key] = w
    return w


def fbank(samples, sr: int = SR, num_bins: int = 80):
    """samples: float waveform in [-1, 1] at 16 kHz. Returns (frames, 80) float32, mean-normalised."""
    np = _np()
    x = np.asarray(samples, dtype=np.float64) * 32768.0  # WeSpeaker scales to the int16 range
    flen, shift, n_fft = 400, 160, 512
    if len(x) < flen:
        return np.zeros((0, num_bins), dtype=np.float32)
    n = 1 + (len(x) - flen) // shift
    idx = np.arange(flen)[None, :] + shift * np.arange(n)[:, None]
    frames = x[idx]
    frames = frames - frames.mean(axis=1, keepdims=True)
    pre = frames.copy()
    pre[:, 1:] = frames[:, 1:] - 0.97 * frames[:, :-1]
    pre[:, 0] = frames[:, 0] - 0.97 * frames[:, 0]
    win = (0.5 - 0.5 * np.cos(2 * math.pi * np.arange(flen) / (flen - 1))) ** 0.85
    spec = np.abs(np.fft.rfft(pre * win, n=n_fft, axis=1)) ** 2
    feats = np.log(np.maximum(spec[:, : n_fft // 2] @ mel_banks(num_bins, n_fft, sr).T, np.finfo(np.float32).eps))
    feats = feats - feats.mean(axis=0, keepdims=True)
    return feats.astype(np.float32)


# ------------------------------------------------------------------ audio helpers

def read_wav(path: Path):
    """Mono float32 at 16 kHz from a PCM WAV (SAPI writes 16-bit; any rate is resampled)."""
    np = _np()
    with wave.open(str(path), "rb") as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if width == 2:
        a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 1:
        a = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 4:
        a = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"unsupported WAV sample width {width}")
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return resample(a, rate)


def resample(a, rate: int):
    np = _np()
    if rate == SR or len(a) == 0:
        return np.asarray(a, dtype=np.float32)
    n = int(round(len(a) * SR / rate))
    return np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)


def trim_silence(a, frame: int = 320, keep: float = 0.08):
    """Drops quiet edges (below 15% of the loudest 20 ms) so the print is of speech, not room noise."""
    np = _np()
    if len(a) < frame * 3:
        return a
    n = len(a) // frame
    e = np.sqrt((a[: n * frame].reshape(n, frame) ** 2).mean(axis=1))
    loud = np.where(e > keep * e.max())[0]
    if len(loud) == 0:
        return a
    s, t = max(0, loud[0] - 4), min(n, loud[-1] + 5)
    return a[s * frame: t * frame]


# ------------------------------------------------------------------ model

class Embedder:
    def __init__(self, model: Path):
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = 2  # i5-6300U: 2 cores; leave room for the rest
        so.log_severity_level = 3
        self.sess = ort.InferenceSession(str(model), so, providers=["CPUExecutionProvider"])
        self.inp = self.sess.get_inputs()[0].name
        self.out = self.sess.get_outputs()[-1].name

    def embed(self, samples):
        np = _np()
        a = trim_silence(np.asarray(samples, dtype=np.float32))
        if len(a) < MIN_SECONDS * SR:
            raise ValueError("too short")
        f = fbank(a)[None, :, :]
        e = self.sess.run([self.out], {self.inp: f})[0].reshape(-1)
        return e / (np.linalg.norm(e) + 1e-9)


def cosine(a, b) -> float:
    np = _np()
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    return float(a @ b / ((np.linalg.norm(a) * np.linalg.norm(b)) + 1e-9))


def average(prints):
    np = _np()
    m = np.mean(np.stack([np.asarray(p) for p in prints]), axis=0)
    return m / (np.linalg.norm(m) + 1e-9)


# ------------------------------------------------------------------ stored print

class VoicePrint:
    """voiceid.json in the app folder: {"print": "<DPAPI text>", "n": 3}."""

    def __init__(self, folder: Path, protect, unprotect):
        self.file = folder / "voiceid.json"
        self.protect, self.unprotect = protect, unprotect

    def save(self, vec) -> None:
        data = json.dumps([round(float(x), 6) for x in vec])
        self.file.write_text(json.dumps({"print": self.protect(data), "n": len(vec)}), "utf-8")

    def load(self):
        try:
            d = json.loads(self.file.read_text("utf-8"))
            raw = self.unprotect(d["print"])
            return json.loads(raw) if raw else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def exists(self) -> bool:
        return self.file.exists()

    def delete(self) -> None:
        try:
            self.file.unlink()
        except OSError:
            pass


class VoiceId:
    """Glue: loads the model lazily; verify(path) -> (accepted, score)."""

    def __init__(self, app: Path, store: VoicePrint, strictness: callable):
        self.app, self.store, self.strictness = app, store, strictness
        self._emb: Embedder | None = None
        self._print = None
        self.last_score: float | None = None
        self.rejected = 0

    def ready(self) -> bool:
        from . import extras
        return extras.installed(self.app) and self.store.exists()

    def embedder(self) -> Embedder:
        if self._emb is None:
            from . import extras
            extras.activate(self.app)
            self._emb = Embedder(extras.model_path(self.app, "voxceleb_resnet34_LM.onnx"))
        return self._emb

    def enroll(self, clips) -> None:
        prints = [self.embedder().embed(c) for c in clips]
        self.store.save(average(prints))
        self._print = None

    def verify_samples(self, samples) -> tuple[bool, float]:
        if self._print is None:
            self._print = self.store.load()
        if self._print is None:
            return True, 1.0  # no print saved: Voice ID is not set up, accept
        try:
            s = cosine(self.embedder().embed(samples), self._print)
        except ValueError:  # too short to judge: accept rather than lock him out
            return True, 0.0
        self.last_score = s
        ok = s >= STRICTNESS.get(self.strictness(), STRICTNESS["normal"])
        if not ok:
            self.rejected += 1
        return ok, s

    def verify_wav(self, path: Path) -> tuple[bool, float]:
        return self.verify_samples(read_wav(path))
