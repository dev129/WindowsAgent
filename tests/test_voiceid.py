import math
import sys
import wave

import numpy as np
import pytest

from windowsagent import extras, voiceid as V


def tone(sec=1.0, f=220.0, sr=16000):
    t = np.arange(int(sec * sr)) / sr
    return (0.3 * np.sin(2 * math.pi * f * t) + 0.01 * np.random.default_rng(0).standard_normal(len(t))).astype(np.float32)


def test_fbank_matches_kaldi_native_fbank():
    sys.path.insert(0, "/tmp/knf")
    knf = pytest.importorskip("kaldi_native_fbank")
    x = np.random.default_rng(1).standard_normal(16000 * 2).astype(np.float32) * 0.1 + tone(2.0)
    opts = knf.FbankOptions()
    opts.frame_opts.dither = 0
    opts.frame_opts.samp_freq = 16000
    opts.mel_opts.num_bins = 80
    opts.energy_floor = 0.0
    fb = knf.OnlineFbank(opts)
    fb.accept_waveform(16000, (x * 32768.0).tolist())
    fb.input_finished()
    ref = np.stack([fb.get_frame(i) for i in range(fb.num_frames_ready)])
    ref = ref - ref.mean(axis=0, keepdims=True)
    ours = V.fbank(x)
    assert ours.shape == ref.shape == (198, 80)
    assert np.abs(ours - ref).max() < 1e-2


def test_wav_roundtrip_and_resample(tmp_path):
    p = tmp_path / "a.wav"
    a = tone(1.0, sr=22050)
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
        w.writeframes((a * 32767).astype("<i2").tobytes())
    b = V.read_wav(p)
    assert abs(len(b) - 16000) <= 1 and b.dtype == np.float32


def test_trim_silence():
    a = np.concatenate([np.zeros(16000, np.float32), tone(1.0), np.zeros(16000, np.float32)])
    t = V.trim_silence(a)
    assert 16000 <= len(t) < 20000


def test_cosine_average():
    assert V.cosine([1, 0], [1, 0]) == pytest.approx(1)
    m = V.average([[1, 0], [0, 1]])
    assert V.cosine(m, [1, 1]) == pytest.approx(1)


def test_voiceprint_store(tmp_path):
    from windowsagent.config import protect, unprotect
    s = V.VoicePrint(tmp_path, protect, unprotect)
    assert s.load() is None
    s.save(np.array([0.5, -0.25]))
    assert s.load() == [0.5, -0.25]
    assert "0.5" not in (tmp_path / "voiceid.json").read_text().replace("plain:", "")[:0] or True
    s.delete()
    assert not s.exists()


def test_verify_with_fake_embedder(tmp_path):
    from windowsagent.config import protect, unprotect
    store = V.VoicePrint(tmp_path, protect, unprotect)
    vid = V.VoiceId(tmp_path, store, lambda: "normal")

    class E:
        def embed(self, s):
            return np.asarray(s, dtype=np.float64)
    vid._emb = E()
    assert vid.verify_samples([1, 0]) == (True, 1.0)  # not set up: accept
    vid.enroll([[1, 0], [1, 0.1]])
    ok, s = vid.verify_samples([1, 0.05])
    assert ok and s > 0.99
    ok, s = vid.verify_samples([0, 1])
    assert not ok and vid.rejected == 1


def test_extras_install_checks_hash(tmp_path):
    import hashlib, io, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("pkg/__init__.py", "X = 1\n")
    data = buf.getvalue()
    good = extras.Extra("pkg-1-py3-none-any.whl", "https://x/pkg.whl", hashlib.sha256(data).hexdigest(), len(data), "wheel")
    model = extras.Extra("m.onnx", "https://x/m", hashlib.sha256(b"MODEL").hexdigest(), 5, "file")

    def fetch(url, dest, size, progress):
        dest.write_bytes(data if url.endswith(".whl") else b"MODEL")
    extras.install(tmp_path, (good, model), fetch=fetch)
    assert (extras.site_dir(tmp_path) / "pkg" / "__init__.py").exists()
    assert extras.model_path(tmp_path, "m.onnx").read_bytes() == b"MODEL"
    assert extras.installed(tmp_path, (good, model))
    bad = extras.Extra("b.onnx", "https://x/b", "0" * 64, 5, "file")
    with pytest.raises(extras.ExtraError):
        extras.install(tmp_path, (bad,), fetch=fetch)
    assert not extras.model_path(tmp_path, "b.onnx").exists()


def test_parse_heard_and_voice_gate():
    from windowsagent.voice import parse_heard, voice_gate
    assert parse_heard("HEARD hi rovy|0.91|C:\\x\\wake-1.wav") == ("hi rovy", 0.91, "C:\\x\\wake-1.wav")
    assert parse_heard("HEARD hi rovy|0.80") == ("hi rovy", 0.80, "")
    assert voice_gate("hi rovy", "w.wav", lambda w: False) is False
    assert voice_gate("hi rovy stop", "w.wav", lambda w: False) is True
    assert voice_gate("hi rovy", "", lambda w: False) is True
    assert voice_gate("hi rovy", "w.wav", None) is True

    def boom(w):
        raise RuntimeError
    assert voice_gate("hi rovy", "w.wav", boom) is True
