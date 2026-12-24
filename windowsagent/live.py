"""Speech-to-speech voice with the Gemini Live API (BidiGenerateContent over WebSocket).

Mic audio (16 kHz PCM) streams to Gemini while you speak; Gemini detects the end of your speech
itself and streams its spoken answer back (24 kHz PCM), which plays as it arrives. No separate
speech-to-text and text-to-speech round trips, so replies start sooner.

The Live model never touches the laptop. It has one tool, run_on_laptop(request): instant commands
run at once and their result is spoken; anything bigger starts the normal agent (with all its
safety checks and Allow prompts) and the session ends. Screen contents never go to the Live model.

LiveSession's protocol logic is pure (fake websocket, mic and player in tests); Mic and Player
wrap sounddevice on the laptop."""
from __future__ import annotations

import base64
import json
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from . import safety
from .voice import rms

URL = ("wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta."
       "GenerativeService.BidiGenerateContent?key=")
IN_RATE, OUT_RATE = 16000, 24000
CHUNK_MS = 100
SPEECH_RMS = 500  # what counts as "you are speaking" for the latency measurement

TOOL = {"functionDeclarations": [{
    "name": "run_on_laptop",
    "description": ("Do something on the user's Windows laptop: open apps or websites, play media, volume, "
                    "brightness, windows and layouts, search, reminders, timers, notes, Google Calendar, "
                    "typing, clicking, anything in an app. Pass the user's request in their own words. "
                    "The result says what happened."),
    "parameters": {"type": "object", "properties": {
        "request": {"type": "string", "description": "The user's request, in their words"}},
        "required": ["request"]},
}]}


def system_text(language_rule: str, now_text: str, notes: str = "", custom: str = "") -> str:
    parts = [
        "You are Friday, the voice of the Friday assistant on the user's Windows laptop. Talk like a friendly helper: "
        "short answers, one or two sentences.",
        language_rule.replace("Write ask_user questions and the finish summary", "Speak"),
        "You cannot see the screen or change anything on the laptop yourself. For anything to be done on the "
        "laptop (apps, websites, music, volume, windows, search, reminders, timers, notes, calendar, typing, "
        "files), call run_on_laptop once with the user's request in their own words, then tell them the result "
        "in a few words. Never say something is done unless the tool result says so.",
        "Answer general questions and small talk yourself, without the tool.",
        "If the speech is not meant for you (people talking to each other, TV or video sound), stay silent.",
        "Never ask for, repeat or store passwords, OTPs, PINs, card or bank numbers.",
        f"Laptop time now: {now_text}.",
    ]
    if notes:
        parts.append("Notes the user asked you to remember:\n" + notes)
    if custom:
        parts.append("The user's standing instructions:\n" + custom)
    return "\n".join(parts)


def setup_message(model: str, voice: str, system: str, silence_ms: int = 600) -> dict:
    s = {
        "model": model if model.startswith("models/") else "models/" + model,
        "generationConfig": {"responseModalities": ["AUDIO"]},
        "systemInstruction": {"parts": [{"text": system}]},
        "tools": [TOOL],
        "inputAudioTranscription": {},
        "outputAudioTranscription": {},
        "proactivity": {"proactiveAudio": True},
        "realtimeInputConfig": {"automaticActivityDetection": {"silenceDurationMs": int(silence_ms)}},
    }
    if voice:
        s["generationConfig"]["speechConfig"] = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}
    return {"setup": s}


def audio_message(pcm: bytes) -> str:
    return json.dumps({"realtimeInput": {"audio": {"data": base64.b64encode(pcm).decode("ascii"),
                                                   "mimeType": f"audio/pcm;rate={IN_RATE}"}}})


class LiveError(Exception):
    """The session could not start (bad key, model not available, quota). Use the classic voice."""


@dataclass
class ToolResult:
    text: str
    end_session: bool = False  # a bigger task started: close the session after this turn


@dataclass
class Stats:
    first_audio_s: list[float] = field(default_factory=list)  # end of your speech -> first sound back


class LiveSession:
    def __init__(self, ws_factory: Callable[[str], object], api_key: str, setup: dict,
                 run_tool: Callable[[str], ToolResult], mic, player,
                 on_user_text: Callable[[str], None] = lambda t: None,
                 on_model_text: Callable[[str], None] = lambda t: None,
                 status: Callable[[str], None] = lambda t: None,
                 on_ready: Callable[[], None] = lambda: None,
                 idle_s: float = 8.0, max_s: float = 300.0, barge_in: bool = False,
                 clock: Callable[[], float] = time.monotonic):
        self.ws_factory, self.key, self.setup = ws_factory, api_key, setup
        self.run_tool, self.mic, self.player = run_tool, mic, player
        self.on_user_text, self.on_model_text, self.status = on_user_text, on_model_text, status
        self.on_ready = on_ready
        self.idle_s, self.max_s, self.barge_in, self.clock = idle_s, max_s, barge_in, clock
        self.ws = None
        self.stop_event = threading.Event()
        self.ready = threading.Event()
        self.end_after_turn = False
        self.user_text, self.model_text = "", ""
        self.last_activity = clock()
        self.last_speech = 0.0
        self.waiting_first_audio = False
        self.in_turn = False
        self.stats = Stats()
        self.close_reason = ""

    # ---------------------------------------------------------------- run
    def run(self) -> str:
        """Blocking. Returns why it ended: "idle", "task", "stopped", "max", "server: ..."."""
        try:
            self.ws = self.ws_factory(URL + self.key)
        except Exception as e:  # noqa: BLE001 - network / handshake
            raise LiveError(_clean(str(e), self.key)) from e
        try:
            self.ws.send_text(json.dumps(self.setup))
            first = json.loads(self.ws.recv())
        except Exception as e:  # noqa: BLE001
            self._close()
            raise LiveError(_clean(str(e), self.key)) from e
        if "setupComplete" not in first:
            self._close()
            raise LiveError("no setupComplete: " + _clean(json.dumps(first)[:200], self.key))
        self.ready.set()
        self.on_ready()
        self.status("Sun raha hoon…")
        self.last_activity = self.clock()
        reader = threading.Thread(target=self._read_loop, name="live-read", daemon=True)
        reader.start()
        start = self.clock()
        try:
            for chunk in self.mic.chunks(self.stop_event):
                now = self.clock()
                if self.stop_event.is_set():
                    break
                if now - start > self.max_s:
                    self.close_reason = self.close_reason or "max"
                    break
                speaking_back = self.player.busy()
                if rms(chunk) >= SPEECH_RMS and not speaking_back:
                    self.last_speech = now
                    self.last_activity = now
                if speaking_back and not self.barge_in:
                    self.last_activity = now
                    continue  # half duplex: don't send our own voice back to Gemini
                self.ws.send_text(audio_message(chunk))
                quiet = now - self.last_activity
                limit = 0.5 if self.end_after_turn else self.idle_s
                if not speaking_back and ((not self.in_turn and quiet > limit) or quiet > limit + 10):
                    self.close_reason = self.close_reason or ("task" if self.end_after_turn else "idle")
                    break
        except Exception as e:  # noqa: BLE001 - socket dropped
            self.close_reason = self.close_reason or "server: " + _clean(str(e), self.key)
        finally:
            self.stop_event.set()
            self._close()
            reader.join(2)
        return self.close_reason or "stopped"

    def stop(self) -> None:
        self.close_reason = self.close_reason or "stopped"
        self.stop_event.set()
        self.player.flush()

    # ---------------------------------------------------------------- server messages
    def _read_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                raw = self.ws.recv()
            except Exception as e:  # noqa: BLE001 - closed
                code = getattr(e, "code", 0)
                if not self.stop_event.is_set():
                    self.close_reason = self.close_reason or (
                        f"server: {code} {_clean(getattr(e, 'reason', str(e)), self.key)}".strip())
                self.stop_event.set()
                return
            try:
                self.handle(json.loads(raw))
            except ValueError:
                continue

    def handle(self, msg: dict) -> None:
        now = self.clock()
        sc = msg.get("serverContent")
        if sc:
            self.last_activity = now
            it = (sc.get("inputTranscription") or {}).get("text")
            if it:
                self.in_turn = True
                self.waiting_first_audio = True
                self.user_text += it
            for part in (sc.get("modelTurn") or {}).get("parts") or []:
                data = (part.get("inlineData") or {}).get("data")
                if data:
                    self.in_turn = True
                    if self.waiting_first_audio and self.last_speech:
                        self.stats.first_audio_s.append(round(now - self.last_speech, 2))
                        self.waiting_first_audio = False
                    self.player.feed(base64.b64decode(data))
                    self.status("Bol raha hoon…")
            ot = (sc.get("outputTranscription") or {}).get("text")
            if ot:
                self.model_text += ot
            if sc.get("interrupted"):
                self.player.flush()
            if sc.get("turnComplete"):
                self._flush_texts()
                self.in_turn = False
                self.status("Sun raha hoon…" if not self.end_after_turn else "Kaam chalu…")
        tc = msg.get("toolCall")
        if tc:
            self.last_activity = now
            self.in_turn = True
            self._flush_texts(model=False)
            responses = []
            for fc in tc.get("functionCalls") or []:
                req = str((fc.get("args") or {}).get("request", "")).strip()
                if fc.get("name") != "run_on_laptop" or not req:
                    res = ToolResult("Unknown tool or empty request.")
                else:
                    self.status("Kar raha hoon…")
                    try:
                        res = self.run_tool(req)
                    except Exception as e:  # noqa: BLE001
                        res = ToolResult(f"It failed ({type(e).__name__}).")
                if res.end_session:
                    self.end_after_turn = True
                responses.append({"id": fc.get("id"), "name": fc.get("name"),
                                  "response": {"result": safety.mask_secrets(res.text)[:800]}})  # 1.0.1: shorter = spoken sooner
            self.ws.send_text(json.dumps({"toolResponse": {"functionResponses": responses}}))
        if "goAway" in msg:
            self.close_reason = self.close_reason or "server: going away"
            self.stop_event.set()

    def _flush_texts(self, model: bool = True) -> None:
        u = " ".join(self.user_text.split())
        if u:
            self.on_user_text(safety.mask_secrets(u))
        self.user_text = ""
        if model:
            m = " ".join(self.model_text.split())
            if m:
                self.on_model_text(safety.mask_secrets(m))
            self.model_text = ""

    def _close(self) -> None:
        try:
            if self.ws is not None:
                self.ws.close()
        except Exception:  # noqa: BLE001
            pass


def _clean(text: str, key: str) -> str:
    """Error text without the API key (the key is in the URL)."""
    t = text.replace(key, "***") if key else text
    return safety.mask_secrets(t)[:300]


# ---------------------------------------------------------------------- laptop audio

class Mic:  # pragma: no cover - needs a microphone
    def chunks(self, stop: threading.Event):
        import sounddevice as sd
        frames = IN_RATE * CHUNK_MS // 1000
        with sd.RawInputStream(samplerate=IN_RATE, channels=1, dtype="int16", blocksize=frames) as s:
            while not stop.is_set():
                data, _ = s.read(frames)
                yield bytes(data)


class Player:
    """Plays 24 kHz PCM as it arrives. busy() is true while sound is still coming out."""

    def __init__(self, open_stream: Callable[[], object] | None = None, clock: Callable[[], float] = time.monotonic):
        self._q: queue.Queue[bytes | None] = queue.Queue()
        self._open = open_stream or _open_output
        self.clock = clock
        self._until = 0.0
        self._gen = 0
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def feed(self, pcm: bytes) -> None:
        with self._lock:
            start = max(self.clock(), self._until)
            self._until = start + len(pcm) / (2 * OUT_RATE)
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="live-play", daemon=True)
            self._thread.start()
        self._q.put(pcm)

    def busy(self) -> bool:
        return self.clock() < self._until + 0.3  # + echo tail

    def flush(self) -> None:
        with self._lock:
            self._gen += 1
            self._until = 0.0
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break

    def _run(self) -> None:  # pragma: no cover - audio device
        stream = self._open()
        try:
            while True:
                pcm = self._q.get()
                if pcm is None:
                    break
                stream.write(pcm)
        finally:
            try:
                stream.close()
            except Exception:  # noqa: BLE001
                pass


def _open_output():  # pragma: no cover - audio device
    import sounddevice as sd
    s = sd.RawOutputStream(samplerate=OUT_RATE, channels=1, dtype="int16")
    s.start()
    return s
