"""How loud the laptop's speakers are right now (Windows Core Audio peak meter, plain comtypes).

0.7.2: the wake word ignores what it "hears" while a video or song is playing, so YouTube can't wake
Friday. Every call is safe to fail: no meter means no gate (0.0).

0.10.1: with earphones the video's sound often goes to a different output than "the default speakers"
(a Bluetooth headset switches to its hands-free "Headset" output as soon as its mic is open, and that is
the default *communications* device). The old meter watched only the default media output, saw
silence, and let the video's speech wake Friday. Now every active output is watched (the default for
media, console and communications, plus every other active one), and the loudest counts."""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from collections import deque

MEDIA_PEAK = 0.002  # above this, sound is coming out (0.10.1: was 0.02, which a quiet video stays under)


def media_playing(peaks, threshold: float = MEDIA_PEAK) -> bool:
    """Pure: True when the recent output peaks show sound playing (tested on Linux)."""
    return any(p > threshold for p in peaks)


def loudest(peaks) -> float:
    """Pure: the loudest of the outputs' peaks (missing ones count as 0)."""
    vals = [float(p) for p in peaks if p is not None]
    return max(vals) if vals else 0.0


def _com():  # pragma: no cover - Windows
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from ctypes import POINTER, c_float, c_uint, c_void_p
    from ctypes.wintypes import DWORD, LPCWSTR

    class IAudioMeterInformation(IUnknown):
        _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
        _methods_ = [COMMETHOD([], HRESULT, "GetPeakValue", (["out"], POINTER(c_float), "pfPeak"))]

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], DWORD, "dwClsCtx"),
                               (["in"], c_void_p, "pActivationParams"), (["out"], POINTER(POINTER(IUnknown)), "ppInterface")),
                     COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], DWORD, "stgmAccess"), (["out"], POINTER(c_void_p), "pp")),
                     COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(LPCWSTR), "ppstrId")),
                     COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(DWORD), "pdwState"))]

    class IMMDeviceCollection(IUnknown):
        _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
        _methods_ = [COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_uint), "pcDevices")),
                     COMMETHOD([], HRESULT, "Item", (["in"], c_uint, "nDevice"), (["out"], POINTER(POINTER(IMMDevice)), "ppDevice"))]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_uint, "dataFlow"), (["in"], DWORD, "dwStateMask"),
                               (["out"], POINTER(POINTER(IMMDeviceCollection)), "ppDevices")),
                     COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_uint, "dataFlow"), (["in"], c_uint, "role"),
                               (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint"))]

    enum = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IMMDeviceEnumerator,
                                     comtypes.CLSCTX_INPROC_SERVER)
    return enum, IAudioMeterInformation


def _activate(dev, IAudioMeterInformation):  # pragma: no cover - Windows
    import comtypes
    unk = dev.Activate(ctypes.byref(IAudioMeterInformation._iid_), comtypes.CLSCTX_ALL, None)
    return unk.QueryInterface(IAudioMeterInformation)


def _make_meter():  # pragma: no cover - Windows
    """The default media output only (kept for meter_check and older callers)."""
    enum, IAMI = _com()
    return _activate(enum.GetDefaultAudioEndpoint(0, 1), IAMI)  # eRender, eMultimedia


def _make_meters() -> list:  # pragma: no cover - Windows
    """0.10.1: a meter for every output sound can go to: the defaults for console (0), media (1) and
    communications (2, a Bluetooth headset's hands-free side), then every other active output."""
    enum, IAMI = _com()
    devs = []
    for role in (0, 1, 2):
        try:
            devs.append(enum.GetDefaultAudioEndpoint(0, role))
        except Exception:  # noqa: BLE001 - no device for that role
            pass
    try:
        col = enum.EnumAudioEndpoints(0, 1)  # eRender, DEVICE_STATE_ACTIVE
        for i in range(int(col.GetCount())):
            try:
                devs.append(col.Item(i))
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass
    meters, seen = [], set()
    for d in devs:
        try:
            key = str(d.GetId())
        except Exception:  # noqa: BLE001
            key = str(id(d))
        if key in seen:
            continue
        seen.add(key)
        try:
            meters.append(_activate(d, IAMI))
        except Exception:  # noqa: BLE001
            pass
    return meters


class OutputMeter:
    """Samples the speaker peak 5 times a second while the wake word listens; playing() looks at
    the last 2 seconds (a sentence in a video has short gaps)."""

    def __init__(self, window_s: float = 4.0, every_s: float = 0.2):
        self.peaks: deque = deque(maxlen=max(1, int(window_s / every_s)))
        self.every = every_s
        self._stop = threading.Event()
        self._thread = None
        self.error = ""
        self.outputs = 0  # how many outputs were watched last time (Diagnose)

    def start(self) -> None:
        if sys.platform != "win32" or self._thread:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="speaker-meter", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread = None

    def _run(self) -> None:  # pragma: no cover - Windows
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            return
        meters, made_at = None, 0.0
        while not self._stop.wait(self.every):
            try:
                # follow plugged-in earphones and Bluetooth switching to hands-free within 5 seconds
                if not meters or time.monotonic() - made_at > 5:
                    meters, made_at = _make_meters(), time.monotonic()
                    self.outputs = len(meters)
                vals = []
                for m in meters:
                    try:
                        vals.append(float(m.GetPeakValue()))
                    except Exception:  # noqa: BLE001 - that output went away
                        made_at = 0.0
                self.peaks.append(loudest(vals))
                self.error = "" if meters else "no audio output found"
            except Exception as e:  # noqa: BLE001 - no audio device etc.: no gate
                self.error = str(e) or type(e).__name__
                meters = None
                self.peaks.append(0.0)

    def playing(self) -> bool:
        return media_playing(list(self.peaks))

    def recent_peak(self) -> float:
        return loudest(list(self.peaks))

    def reliable(self) -> bool:
        """False when the meter can't see any output (then the wake word asks for a much clearer
        "hi rovy", because a video can't be told apart)."""
        return self._thread is not None and not self.error and self.outputs > 0
