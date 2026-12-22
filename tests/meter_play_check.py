"""CI only (Windows + a virtual sound card): 0.10.1, the speaker check really sees a video's sound.

Plays a loud and a very quiet sound through the default output and checks Rovy's meter calls it
"playing" both times, that a "hi rovy" heard meanwhile is ignored, and that after the sound stops the
meter goes quiet again and "hi rovy" wakes Rovy."""
import io
import json
import math
import struct
import sys
import tempfile
import time
import wave
import winsound
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from windowsagent import audiometer as AM, voice as V  # noqa: E402


def tone(path: Path, amp: float, seconds: float = 4.0, rate: int = 44100) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        frames = bytearray()
        for i in range(int(rate * seconds)):
            # speech-like: 220 Hz with a 4 Hz syllable envelope
            env = 0.5 + 0.5 * math.sin(2 * math.pi * 4 * i / rate)
            frames += struct.pack("<h", int(32767 * amp * env * math.sin(2 * math.pi * 220 * i / rate)))
        w.writeframes(bytes(frames))


def wake_while(meter) -> list:
    heard = []
    w = V.WakeListener(["hi rovy"], heard.append, lambda e: None)
    w.meter = meter
    w.proc = type("P", (), {"stdout": io.StringIO("HEARD hi rovy|0.95|\n"), "poll": lambda self: 0})()
    w._read()
    return heard + list(w.recent)


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    loud, quiet = tmp / "loud.wav", tmp / "quiet.wav"
    tone(loud, 0.5)
    tone(quiet, 0.01)  # a video at very low volume
    m = AM.OutputMeter()
    m.start()
    time.sleep(6)  # quiet room first (the 4 s window empties)
    res = {"outputs": m.outputs, "error": m.error, "quiet_room_playing": m.playing(), "reliable": m.reliable()}
    res["quiet_room_wake"] = wake_while(m)
    for name, f in (("loud", loud), ("quiet", quiet)):
        winsound.PlaySound(str(f), winsound.SND_FILENAME | winsound.SND_ASYNC)
        time.sleep(1.5)
        res[f"{name}_playing"] = m.playing()
        res[f"{name}_peak"] = round(m.recent_peak(), 4)
        res[f"{name}_wake"] = wake_while(m)
        time.sleep(3)
        winsound.PlaySound(None, 0)
        time.sleep(5)
    res["after_playing"] = m.playing()
    m.stop()
    print("METER PLAY", json.dumps(res), flush=True)
    assert res["reliable"] and res["outputs"] >= 1, res
    assert not res["quiet_room_playing"] and res["quiet_room_wake"][0] == "hi rovy", res
    assert res["loud_playing"] and res["quiet_playing"], res
    assert all("sound playing" in x for x in res["loud_wake"] + res["quiet_wake"]), res
    assert not res["after_playing"], res
    print("METER PLAY OK", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
