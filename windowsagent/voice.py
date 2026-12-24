"""Voice: "Hey Jarvis" wake word, recording until you stop talking, Gemini speech-to-text (Hinglish),
and spoken replies (Gemini TTS, Windows voice as fallback). Everything heavy runs at Google, so an
i5 laptop with no GPU is enough. Nothing here types or clicks: text goes to AgentApp.submit like typed text.

Pure helpers (wav, RMS, endpointer, Gemini request/response) are tested on Linux; the Windows parts
(PowerShell wake listener, sounddevice microphone, winsound playback, SAPI) are imported lazily."""
from __future__ import annotations

import array
import base64
import io
import json
import math
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path
from typing import Callable

from . import safety

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
RATE = 16000
FRAME_MS = 30
WAKE_SCRIPT = Path(__file__).resolve().parent / "wake.ps1"

STT_PROMPT = (
    "Transcribe this voice command exactly as spoken, in the language the speaker used. The speaker is Indian "
    "and often mixes Hindi and English (Hinglish): write Hindi words in Roman letters (for example 'Chrome kholo "
    "aur YouTube pe lofi chalao') and English words in English. Any other language (Kannada, Tamil, Marathi, "
    "Spanish, ...) stays in that language and its own script. Output only the transcript on one line, with no "
    "quotes and no explanation. If there is no clear speech, output exactly: <none>")
FOLLOW_UP_RULE = (
    " This clip was recorded without a wake word, right after the assistant finished speaking. If the speech is "
    "not a command or question for the assistant (people talking to each other, TV or video audio, a phone "
    "call, or the assistant's own voice), output exactly: <none>")


# ---------------------------------------------------------------------- audio helpers (pure)

def pcm16_to_wav(pcm: bytes, rate: int = RATE, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def rms(frame: bytes) -> float:
    a = array.array("h")
    a.frombytes(frame[: len(frame) // 2 * 2])
    if sys.byteorder == "big":  # pragma: no cover
        a.byteswap()
    if not a:
        return 0.0
    return math.sqrt(sum(x * x for x in a) / len(a))


class Endpointer:
    """Decides when an utterance starts and ends from 30 ms frames of 16-bit mono audio.
    feed(frame) returns "wait" (no speech yet), "speech", "done" (speech then ~0.8 s silence),
    "timeout" (no speech at all) or "max" (12 s cap)."""

    def __init__(self, rate: int = RATE, frame_ms: int = FRAME_MS, silence_ms: int = 800, max_s: float = 12.0,
                 start_timeout_s: float = 6.0, min_speech_ms: int = 240, floor: float = 350.0):
        self.frame_ms = frame_ms
        self.silence_frames = silence_ms // frame_ms
        self.max_frames = int(max_s * 1000 / frame_ms)
        self.start_frames = int(start_timeout_s * 1000 / frame_ms)
        self.min_speech = max(1, min_speech_ms // frame_ms)
        self.floor = floor
        self.noise: float | None = None
        self.n = 0
        self.speech = 0
        self.quiet = 0
        self.started = False

    def threshold(self) -> float:
        return max(self.floor, (self.noise or 0.0) * 3.0)

    def feed(self, frame: bytes) -> str:
        self.n += 1
        level = rms(frame)
        loud = level > self.threshold()
        if not self.started:
            if not loud:  # learn the room's noise from quiet frames
                self.noise = level if self.noise is None else 0.9 * self.noise + 0.1 * level
                self.speech = 0
            else:
                self.speech += 1
                if self.speech >= self.min_speech:
                    self.started = True
            if self.n >= self.start_frames and not self.started:
                return "timeout"
            return "speech" if self.started else "wait"
        if loud:
            self.quiet = 0
        else:
            self.quiet += 1
        if self.n >= self.max_frames:
            return "max"
        return "done" if self.quiet >= self.silence_frames else "speech"


# ---------------------------------------------------------------------- Gemini speech

class VoiceError(Exception):
    pass


def _http_post(url: str, key: str, body: dict, timeout: float = 60) -> tuple[int, str]:
    r = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                               headers={"content-type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise VoiceError(f"Gemini tak nahi pahunch paaya: {e}") from e


def _err(code: int, text: str) -> str:
    try:
        msg = (json.loads(text).get("error") or {}).get("message") or text[:200]
    except (ValueError, AttributeError):
        msg = text[:200]
    if code == 429:
        return "Gemini free quota/rate limit: " + msg
    if code in (401, 403):
        return "Gemini API key nahi chali, Settings mein check karo."
    return f"Gemini error {code}: {msg}"


class GeminiVoice:
    def __init__(self, api_key: Callable[[], str | None], stt_model: Callable[[], str],
                 tts_model: Callable[[], str], tts_voice: Callable[[], str],
                 post: Callable[[str, str, dict], tuple[int, str]] | None = None):
        self.key, self.stt_model, self.tts_model, self.tts_voice = api_key, stt_model, tts_model, tts_voice
        self.post = post or _http_post
        self.no_thinking = False

    def _url(self, model: str) -> str:
        return f"{GEMINI_BASE}/{urllib.parse.quote(model, safe='')}:generateContent"

    def stt_body(self, wav: bytes, follow_up: bool = False, mime: str = "audio/wav") -> dict:
        body = {
            "contents": [{"role": "user", "parts": [
                {"text": STT_PROMPT + (FOLLOW_UP_RULE if follow_up else "")},
                {"inlineData": {"mimeType": mime, "data": base64.b64encode(wav).decode("ascii")}}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 256},
        }
        if not self.no_thinking:  # 1.0.1: "minimal" is the fastest; "low" if the model refuses it
            level = "low" if getattr(self, "minimal_rejected", False) else "minimal"
            body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": level}
        return body

    def transcribe(self, wav: bytes, follow_up: bool = False, mime: str = "audio/wav") -> str:
        key = self.key()
        if not key:
            raise VoiceError("Voice ke liye Settings mein Gemini API key daalo.")
        for _ in range(3):
            code, text = self.post(self._url(self.stt_model()), key, self.stt_body(wav, follow_up, mime))
            if code == 400 and not self.no_thinking and "thinking" in text.lower():
                if not getattr(self, "minimal_rejected", False):
                    self.minimal_rejected = True
                    continue
                self.no_thinking = True
                continue
            break
        if not 200 <= code < 300:
            raise VoiceError(_err(code, text))
        g = json.loads(text)
        parts = (((g.get("candidates") or [{}])[0] or {}).get("content") or {}).get("parts") or []
        out = " ".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        out = out.strip().strip('"').strip()
        if not out or out.lower().strip("<>. ") == "none":
            return ""
        return safety.mask_secrets(" ".join(out.split()))

    def tts_body(self, text: str) -> dict:
        return {
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.tts_voice()}}},
            },
        }

    def tts(self, text: str) -> bytes:
        """WAV bytes for the text."""
        key = self.key()
        if not key:
            raise VoiceError("no key")
        code, body = self.post(self._url(self.tts_model()), key, self.tts_body(text))
        if not 200 <= code < 300:
            raise VoiceError(_err(code, body))
        return audio_from_response(json.loads(body))


def audio_from_response(g: dict) -> bytes:
    for cand in g.get("candidates") or []:
        for p in ((cand or {}).get("content") or {}).get("parts") or []:
            inline = p.get("inlineData") or p.get("inline_data")
            if inline and inline.get("data"):
                raw = base64.b64decode(inline["data"])
                if raw[:4] == b"RIFF":
                    return raw
                mime = (inline.get("mimeType") or inline.get("mime_type") or "").lower()
                m = re.search(r"rate=(\d+)", mime)
                return pcm16_to_wav(raw, int(m.group(1)) if m else 24000)
    raise VoiceError("Gemini ne audio nahi bheja.")


# ---------------------------------------------------------------------- what to say

_HINGLISH = set("""hai hain tha thi the nahi nahin kya kyu kyun kyon haan han aur toh to bhi abhi kuch koi baat
kar karo kiya kiye karna karunga karenga raha rahi rahe gaya gayi diya di dena bolo batao theek thik accha acha
aap tum mujhe tumhe tumhara tumhari kaise kab kahan yeh ye woh wo mein main ka ki ke ko se ne lekin bahut thoda
chahiye sakta sakte hoga hogi baad pehle aaj kal khol kholo khol diya laga lagao yaad dilaunga hue hua""".split())


def is_hinglish(text: str) -> bool:
    if re.search("[\u0900-\u097f]", text):
        return True
    words = re.findall(r"[a-z]+", text.lower())
    hits = sum(w in _HINGLISH for w in words)
    return hits >= 2 and hits >= 0.2 * max(1, len(words))


def speakable(text: str, limit: int = 350) -> str:
    """Strip emoji/markdown and secrets; keep it short enough to say."""
    t = safety.mask_secrets(text or "")
    t = re.sub(r"https?://\S+", "link", t)
    t = re.sub(r"[*_`#>\[\]|]", " ", t)
    t = re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\ufe0f]", " ", t)
    t = " ".join(t.split())
    if len(t) > limit:
        cut = t[:limit]
        t = cut[: max(cut.rfind(". "), cut.rfind("। "), limit // 2)].rstrip(" ,") + "."
    return t


# ---------------------------------------------------------------------- Windows parts

class Speaker:
    """Says replies on a background thread, one at a time. Gemini TTS first, then the Windows voice."""

    def __init__(self, gemini: GeminiVoice | None, enabled: Callable[[], bool],
                 play_wav: Callable[[bytes], None] | None = None, sapi_say: Callable[[str], None] | None = None,
                 log: Callable[[str], None] = lambda s: None):
        self.gemini, self.enabled, self.log = gemini, enabled, log
        self.play_wav = play_wav or _winsound_play
        self.sapi_say = sapi_say or _sapi_say
        self.speaking = threading.Event()
        self._q: queue.Queue[str] = queue.Queue()
        self._gemini_failed = 0
        self._gen = 0  # 1.0.1: Stop bumps this; a reply started before the Stop drops its unspoken sentences
        self.timings_left = 3  # log the first few timings so live vs classic can be compared
        threading.Thread(target=self._run, name="speaker", daemon=True).start()

    def say(self, text: str) -> None:
        t = speakable(text)
        if t and self.enabled():
            self._q.put(t)

    def idle(self) -> bool:
        return self._q.empty() and not self.speaking.is_set()

    def stop(self) -> None:
        self._gen += 1
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        try:
            import winsound
            winsound.PlaySound(None, 0)
        except Exception:
            pass

    def _run(self) -> None:
        while True:
            t = self._q.get()
            self.speaking.set()
            try:
                self.speak_now(t)
            finally:
                if self._q.empty():
                    self.speaking.clear()

    def speak_now(self, t: str) -> str:
        """Returns which engine spoke: "gemini", "windows" or ""."""
        chunks = split_sentences(t)
        if self.gemini is not None and self._gemini_failed < 3 and len(chunks) > 1:
            return self._speak_chunks(chunks, self._gen)
        if self.gemini is not None and self._gemini_failed < 3:
            try:
                t0 = time.monotonic()
                wav = self.gemini.tts(t)
                if self.timings_left > 0:
                    self.timings_left -= 1
                    self.log(f"Purani voice: awaaz banne mein {time.monotonic() - t0:.1f} sec laga.")
                self.play_wav(wav)
                self._gemini_failed = 0
                return "gemini"
            except Exception as e:
                self._gemini_failed += 1
                if self._gemini_failed == 1:
                    self.log(f"Gemini voice nahi chali ({e}); Windows ki awaaz use kar raha hoon.")
        try:
            self.sapi_say(t)
            return "windows"
        except Exception:
            return ""


    def _speak_chunks(self, chunks: list[str], gen: int) -> str:
        """1.0.1: the first sentence's audio is made at once and played while the next ones are made, so
        speaking starts after one short sentence, not after the whole reply (5.4 s seen on 23 Dec)."""
        n = len(chunks)
        out: list = [None] * n
        ready = [threading.Event() for _ in range(n)]

        def make(i: int) -> None:
            try:
                out[i] = ("ok", self.gemini.tts(chunks[i]))
            except Exception as e:  # noqa: BLE001 - falls back to the Windows voice
                out[i] = ("err", e)
            finally:
                ready[i].set()

        def halted() -> bool:
            return self._gen != gen

        def wait_for(i: int) -> bool:
            end = time.monotonic() + 60
            while not ready[i].wait(0.1):
                if halted() or time.monotonic() > end:
                    return False
            return True

        t0 = time.monotonic()
        threading.Thread(target=make, args=(0,), name="tts-0", daemon=True).start()
        for i in range(n):
            if i + 1 < n:
                threading.Thread(target=make, args=(i + 1,), name=f"tts-{i + 1}", daemon=True).start()
            got = wait_for(i)
            if halted():
                return "gemini" if i else ""
            if not got or out[i] is None or out[i][0] != "ok":
                err = out[i][1] if out[i] else "no audio in 60 s"
                self._gemini_failed += 1
                if self._gemini_failed == 1:
                    self.log(f"Gemini voice nahi chali ({err}); Windows ki awaaz use kar raha hoon.")
                try:
                    self.sapi_say(" ".join(chunks[i:]))
                    return "windows"
                except Exception:
                    return "gemini" if i else ""
            if i == 0 and self.timings_left > 0:
                self.timings_left -= 1
                self.log(f"Purani voice: pehli line ki awaaz {time.monotonic() - t0:.1f} sec mein bani.")
            if halted():
                return "gemini"
            self.play_wav(out[i][1])
        self._gemini_failed = 0
        return "gemini"


_SENT = re.compile(r"(?<=[.!?।])\s+")


def split_sentences(text: str, first_min: int = 12, most: int = 4) -> list[str]:
    """Sentences to speak one by one: a very short first one is joined to the next, at most `most` parts."""
    parts = [p.strip() for p in _SENT.split((text or "").strip()) if p.strip()]
    if not parts:
        return []
    while len(parts) > 1 and len(parts[0]) < first_min:
        parts[0:2] = [parts[0] + " " + parts[1]]
    if len(parts) > most:
        parts = parts[: most - 1] + [" ".join(parts[most - 1:])]
    return parts


def _winsound_play(wav: bytes) -> None:  # pragma: no cover - Windows
    import winsound
    winsound.PlaySound(wav, winsound.SND_MEMORY | winsound.SND_NODEFAULT)


_SAPI = threading.local()


def _sapi_say(text: str) -> None:  # pragma: no cover - Windows
    import comtypes.client
    v = getattr(_SAPI, "voice", None)
    if v is None:
        import comtypes
        comtypes.CoInitialize()
        v = comtypes.client.CreateObject("SAPI.SpVoice")
        _SAPI.voice = v
        _SAPI.hindi = None
        try:
            voices = v.GetVoices()
            for i in range(voices.Count):
                tok = voices.Item(i)
                d = tok.GetDescription()
                if re.search(r"hindi|hi-in|kalpana|hemant|swara|madhur", d, re.I):
                    _SAPI.hindi = tok
                    break
        except Exception:
            pass
        _SAPI.default = v.Voice
    if is_hinglish(text) and _SAPI.hindi is not None:
        v.Voice = _SAPI.hindi
    else:
        v.Voice = _SAPI.default
    v.Speak(text, 0)


def chime() -> None:  # pragma: no cover - Windows
    try:
        import winsound
        winsound.Beep(880, 90)
        winsound.Beep(1320, 90)
    except Exception:
        pass


class Recorder:  # pragma: no cover - needs a microphone
    """Records one utterance from the default microphone (16 kHz mono)."""

    def record(self, stop: threading.Event | None = None, start_timeout_s: float = 6.0) -> bytes | None:
        import sounddevice as sd
        ep = Endpointer(start_timeout_s=start_timeout_s)
        frame = RATE * FRAME_MS // 1000
        pre: list[bytes] = []
        out: list[bytes] = []
        with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=frame) as stream:
            while True:
                if stop is not None and stop.is_set():
                    return None
                data, _overflow = stream.read(frame)
                data = bytes(data)
                state = ep.feed(data)
                if state == "wait":
                    pre = (pre + [data])[-10:]  # keep 300 ms before speech starts
                    continue
                if state == "timeout":
                    return None
                if not out:
                    out.extend(pre)
                out.append(data)
                if state in ("done", "max"):
                    return b"".join(out)


WAKE_MIN_CONF = 0.75  # 0.7.2: was 0.55, which let video speech through
WAKE_STRICT_CONF = 0.9  # 0.10.1: when the speaker meter can't see the outputs
DECOYS = ("hi", "hey", "okay", "ok", "hello", "hi there", "hey there", "rolling", "roti", "robbie", "ruby", "rocky",
          "honey", "money", "every", "very", "row", "rove", "road", "lovely", "rover", "royal", "high", "hire",
          "the video", "subscribe", "like", "and", "so", "yes", "no", "right", "really", "you know", "actually",
          "today", "everyone", "guys", "what", "now", "here", "there", "this", "that", "music", "game", "play",
          # 0.12: the wake word is "friday", an everyday word: these phrases soak it up when said in passing
          "this friday", "on friday", "next friday", "last friday", "black friday", "friday night", "by friday",
          "till friday", "every friday", "friday morning", "happy friday", "fried", "fry", "freddy", "finally",
          "fight", "five", "fire", "frida", "fred")


def is_wake_phrase(phrase: str, wake_phrases: list[str]) -> bool:
    p = re.sub(r"[^a-z ]", "", (phrase or "").lower()).strip()
    return any(p in (w, w + " stop") for w in (re.sub(r"[^a-z ]", "", x.lower()).strip() for x in wake_phrases) if w)


def wake_line(phrase: str, conf: float, verdict: str, peak: float, outputs: int, error: str) -> str:
    """Pure: one Diagnose line about a wake decision (no audio, no transcript beyond the phrase)."""
    import datetime as _d
    sound = f"sound out {peak:.3f} on {outputs} output(s)" if not error else f"speaker check off ({error[:60]})"
    return f"{_d.datetime.now():%H:%M:%S} \"{phrase[:30]}\" {conf:.2f} → {verdict} · {sound}"


def wake_accept(phrase: str, conf: float, wake_phrases: list[str], media_playing: bool,
                min_conf: float = WAKE_MIN_CONF) -> bool:
    """Pure (tested): wake only on one of his wake phrases (or "<phrase> stop"), said clearly, and never
    while sound is coming out of the speakers (a video or song)."""
    p = re.sub(r"[^a-z ]", "", (phrase or "").lower()).strip()
    wakes = [re.sub(r"[^a-z ]", "", w.lower()).strip() for w in wake_phrases]
    if not p or not any(p == w or p == w + " stop" for w in wakes if w):
        return False
    if conf < min_conf:
        return False
    if p.endswith(" stop"):
        return True  # "hi rovy stop" works while Friday itself is talking (that sound is ours)
    return not media_playing


def parse_heard(line: str) -> tuple[str, float, str]:
    """'HEARD hi rovy|0.91|C:\\..\\wake-1.wav' -> ('hi rovy', 0.91, path). Path is '' without Voice ID."""
    parts = line[6:].split("|") if line.startswith("HEARD ") else [""]
    phrase = parts[0].strip()
    try:
        conf = float(parts[1]) if len(parts) > 1 else 0.0
    except ValueError:
        conf = 0.0
    return phrase, conf, (parts[2].strip() if len(parts) > 2 else "")


def voice_gate(phrase: str, wav: str, check: Callable[[str], bool] | None) -> bool:
    """Pure (tested): with Voice ID on, a wake phrase counts only if `check(wav)` says it is his voice.
    "... stop" always counts (stopping is always safe), and so does a phrase with no audio saved."""
    if check is None or not wav or phrase.strip().lower().endswith(" stop"):
        return True
    try:
        return bool(check(wav))
    except Exception:
        return True  # a broken check must not lock him out of his own assistant


class WakeListener:  # pragma: no cover - Windows
    """Runs wake.ps1 and calls on_heard(phrase) for each recognised phrase (confidence >= min_conf)."""

    def __init__(self, phrases: list[str], on_heard: Callable[[str], None], on_error: Callable[[str], None],
                 on_ready: Callable[[str], None] = lambda c: None, min_conf: float = WAKE_MIN_CONF,
                 voice_check: Callable[[str], bool] | None = None, audio_dir: str = ""):
        self.phrases, self.on_heard, self.on_error, self.on_ready = phrases, on_heard, on_error, on_ready
        self.min_conf = min_conf
        self.voice_check, self.audio_dir = voice_check, audio_dir
        self.not_his_voice = 0  # wake words dropped by Voice ID; Diagnose shows it
        self.proc: subprocess.Popen | None = None
        from .audiometer import OutputMeter
        self.meter = OutputMeter()
        self.ignored = 0  # phrases dropped (video playing / unclear); Diagnose shows it
        from collections import deque
        self.recent: deque = deque(maxlen=8)  # 0.10.1: last wake decisions, for Diagnose

    def start(self) -> None:
        clean = [re.sub(r"[^a-z ]", "", p.lower()).strip() for p in self.phrases]
        clean = [p for p in clean if p] or ["hey jarvis"]
        flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
        self.proc = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
             str(WAKE_SCRIPT), "-Phrases", "|".join(clean), "-Extra", "stop",
             "-Decoys", "|".join(d for d in DECOYS if d not in clean)]
            + (["-SaveAudio", self.audio_dir] if self.voice_check is not None and self.audio_dir else []),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", creationflags=flags)
        self.meter.start()
        threading.Thread(target=self._read, name="wake", daemon=True).start()

    def _read(self) -> None:
        p = self.proc
        if p is None or p.stdout is None:
            return
        for line in p.stdout:
            line = line.strip()
            if line.startswith("READY"):
                self.on_ready(line[5:].strip())
            elif line.startswith("ERROR"):
                self.on_error(line[5:].strip())
            elif line.startswith("HEARD "):
                phrase, c, wav = parse_heard(line)
                playing = self.meter.playing()
                need = self.min_conf if self.meter.reliable() else max(self.min_conf, WAKE_STRICT_CONF)
                if not wake_accept(phrase, c, self.phrases, playing, need):
                    self.ignored += 1
                    verdict = "ignored: sound playing" if playing and c >= need else "ignored: not clear"
                elif not voice_gate(phrase, wav, self.voice_check):
                    self.not_his_voice += 1
                    verdict = "ignored: not your voice"
                else:
                    verdict = "woke"
                    self.on_heard(phrase.strip().lower())
                if is_wake_phrase(phrase, self.phrases):
                    self.recent.append(wake_line(phrase, c, verdict, self.meter.recent_peak(), self.meter.outputs,
                                                 self.meter.error))
        if p.poll() not in (None, 0):
            self.on_error("wake listener band ho gaya")

    def stop(self) -> None:
        self.meter.stop()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.proc = None


class VoiceController:  # pragma: no cover - wires Windows parts; logic is small
    """Wake word / push-to-talk -> record -> transcribe -> on_text(text)."""

    def __init__(self, settings, gemini: GeminiVoice, speaker: Speaker, on_text: Callable[[str], None],
                 on_stop: Callable[[], None], status: Callable[[str], None], log: Callable[[str, str], None],
                 busy: Callable[[], bool], make_live: Callable[[], object] | None = None):
        self.settings, self.gemini, self.speaker = settings, gemini, speaker
        self.make_live = make_live  # returns a live.LiveSession, or None to use the classic voice
        self.session = None
        self._live_off_until = 0.0
        self.timings_left = 3
        self.on_text, self.on_stop, self.status, self.log, self.busy = on_text, on_stop, status, log, busy
        self.recorder = Recorder()
        self.voice_check: Callable[[], Callable[[str], bool] | None] | None = None  # 0.9 Voice ID (set by gui)
        self.audio_dir = ""
        self.wake: WakeListener | None = None
        self.listening = threading.Event()
        self._warned = False
        self.wake_error = ""

    def apply_settings(self, restart: bool = False) -> None:
        if restart and self.wake is not None:
            self.wake.stop()
            self.wake = None
            self._warned = False
        if self.settings.voice_on and self.wake is None:
            self.wake_error = ""
            check = self.voice_check() if self.voice_check is not None else None
            self.wake = WakeListener(self.settings.wake_phrases, self._heard, self._wake_error,
                                     lambda c: self.log("system", f"Voice on: bolo \"{self.settings.wake_phrases[0]}\"."),
                                     voice_check=check, audio_dir=self.audio_dir)
            try:
                self.wake.start()
            except OSError as e:
                self._wake_error(str(e))
        elif not self.settings.voice_on and self.wake is not None:
            self.wake.stop()
            self.wake = None

    def shutdown(self) -> None:
        if self.wake:
            self.wake.stop()
            self.wake = None
        self.speaker.stop()

    def _wake_error(self, msg: str) -> None:
        self.wake_error = msg  # Diagnose shows it (0.7.2)
        if not self._warned:
            self._warned = True
            self.log("error", f"Wake word nahi chal raha ({msg}). Tab tak Alt+Space dabake type karo.")
        self.wake = None

    def _heard(self, phrase: str) -> None:
        if phrase.endswith("stop"):
            self.speaker.stop()
            if self.session is not None:
                self.session.stop()
            self.on_stop()
            return
        if self.listening.is_set() or self.speaker.speaking.is_set() or self.busy():
            return
        self.listen()

    on_wake: Callable[[], None] | None = None  # 0.10: the app starts reading the front window meanwhile

    def listen(self) -> None:
        if self.listening.is_set():
            return
        self.speaker.stop()
        if self.on_wake is not None:
            try:
                self.on_wake()
            except Exception:
                pass
        threading.Thread(target=self._listen, name="listen", daemon=True).start()

    def follow_up(self) -> None:
        """After a spoken reply: listen once more for a few seconds, no wake word needed."""
        if not self.settings.follow_up_s or self.listening.is_set():
            return
        threading.Thread(target=self._follow_up, name="follow-up", daemon=True).start()

    def _follow_up(self) -> None:
        import time as _t
        _t.sleep(0.4)
        for _ in range(600):  # wait until the reply has been spoken (max 60 s)
            if not self.speaker.speaking.is_set() and self.speaker.idle():
                break
            _t.sleep(0.1)
        _t.sleep(0.3)  # let the speaker's echo die down
        if self.busy() or self.listening.is_set():
            return
        self._listen(follow_up=True)

    def stop_live(self) -> None:
        if self.session is not None:
            self.session.stop()

    def _listen_live(self) -> bool:
        """Speech-to-speech session. False = it couldn't start, use the classic voice instead."""
        import time as _t
        from .live import LiveError
        if self.make_live is None or _t.monotonic() < self._live_off_until:
            return False
        session = self.make_live()
        if session is None:
            return False
        self.session = session
        self.listening.set()
        try:
            self.status("Jud raha hoon…")
            why = session.run()
        except LiveError as e:
            self._live_off_until = _t.monotonic() + 600  # try Live again in 10 minutes
            self.log("error", f"Live voice nahi chala ({e}). 10 minute ke liye purani voice use kar raha hoon.")
            return False
        finally:
            self.session = None
            self.listening.clear()
        if session.stats.first_audio_s:
            secs = ", ".join(f"{x:.1f}" for x in session.stats.first_audio_s[:3])
            self.log("system", f"Live voice: jawab {secs} sec mein shuru hua (bolna band karne ke baad).")
        if why.startswith("server"):
            self.log("error", f"Live voice band hua: {why}")
        self.status("Theek hai")
        return True

    def _listen(self, follow_up: bool = False) -> None:
        if not follow_up and self._listen_live():
            return
        self.listening.set()
        try:
            chime()
            self.status(f"Aur kuch? ({self.settings.follow_up_s} sec)" if follow_up else "Sun raha hoon…")
            try:
                pcm = self.recorder.record(start_timeout_s=float(self.settings.follow_up_s) if follow_up else 6.0)
            except Exception as e:
                self.log("error", f"Mic nahi khula: {e}. Windows Settings > Privacy > Microphone mein desktop apps allow karo.")
                return
            if not pcm:
                self.status("Theek hai" if follow_up else "Kuch suna nahi")
                return
            self.status("Samajh raha hoon…")
            try:
                t0 = time.monotonic()
                text = self.gemini.transcribe(pcm16_to_wav(pcm), follow_up)
                if self.timings_left > 0:
                    self.timings_left -= 1
                    self.log("system", f"Purani voice: samajhne mein {time.monotonic() - t0:.1f} sec laga.")
            except VoiceError as e:
                self.log("error", str(e))
                return
            if not text:
                self.status("Theek hai" if follow_up else "Samajh nahi aaya, phir se bolo")
                return
            self.on_text(text)
        finally:
            self.listening.clear()
