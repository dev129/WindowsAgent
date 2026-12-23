"""0.10.1: a video on the laptop speakers must not wake Friday."""
from __future__ import annotations

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from windowsagent import audiometer as AM, voice as V  # noqa: E402
from windowsagent.diagnose import Env, run  # noqa: E402


def test_quiet_video_counts_as_playing():
    assert AM.media_playing([0.0, 0.0, 0.005])  # a quiet video (0.7.2's 0.02 missed this)
    assert not AM.media_playing([0.0, 0.0, 0.0])
    assert AM.loudest([0.0, None, 0.3, 0.01]) == 0.3 and AM.loudest([]) == 0.0


class Meter:
    def __init__(self, playing, ok=True, peak=0.0):
        self._p, self._ok, self.outputs, self.error, self._peak = playing, ok, 2 if ok else 0, "" if ok else "E_FAIL", peak

    def playing(self):
        return self._p

    def reliable(self):
        return self._ok

    def recent_peak(self):
        return self._peak

    def start(self):
        pass

    def stop(self):
        pass


def _listen(lines, meter):
    heard = []
    w = V.WakeListener(["hi rovy"], heard.append, lambda e: None)
    w.meter = meter
    w.proc = type("P", (), {"stdout": io.StringIO("\n".join(lines) + "\n"), "poll": lambda self: 0})()
    w._read()
    return heard, w


def test_video_playing_never_wakes():
    heard, w = _listen(["HEARD hi rovy|0.97|", "HEARD hi rovy|0.80|"], Meter(True, peak=0.31))
    assert heard == [] and w.ignored == 2
    assert all("sound playing" in r for r in w.recent) and "0.310 on 2 output" in w.recent[0]


def test_stop_still_works_while_playing():
    heard, w = _listen(["HEARD hi rovy stop|0.9|"], Meter(True))
    assert heard == ["hi rovy stop"]


def test_without_a_working_meter_the_wake_word_must_be_very_clear():
    heard, w = _listen(["HEARD hi rovy|0.80|", "HEARD hi rovy|0.93|"], Meter(False, ok=False))
    assert heard == ["hi rovy"] and "speaker check off" in w.recent[0]
    heard, w = _listen(["HEARD hi rovy|0.80|"], Meter(False))
    assert heard == ["hi rovy"]  # quiet room, meter working: as before


def test_decoys_are_not_logged():
    heard, w = _listen(["HEARD subscribe|0.9|", "HEARD hi rovy|0.5|"], Meter(False, ok=False))
    assert len(w.recent) == 1 and "not clear" in w.recent[0]


def test_diagnose_shows_wakes_and_meter():
    checks = run(Env(version="0.10.1", meter_ok=False, meter_error="no audio output found",
                     wake_recent=['12:00:00 "hi rovy" 0.80 → ignored: sound playing · sound out 0.200 on 1 output(s)']))
    names = [c.name for c in checks]
    assert "Video check" in names and "Wake heard" in names
