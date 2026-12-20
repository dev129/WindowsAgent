"""How loud the laptop's speakers are right now (Windows Core Audio peak meter, plain comtypes).

0.7.2: the wake word ignores what it "hears" while a video or song is playing, so YouTube can't wake
Rovy. Every call is safe to fail: no meter means no gate (0.0)."""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from collections import deque

MEDIA_PEAK = 0.02  # above this, sound is coming out of the speakers


def media_playing(peaks, threshold: float = MEDIA_PEAK) -> bool:
    """Pure: True when the recent output peaks show sound playing (tested on Linux)."""
    return any(p > threshold for p in peaks)


def _make_meter():  # pragma: no cover - Windows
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

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_uint, "dataFlow"), (["in"], DWORD, "dwStateMask"),
                               (["out"], POINTER(c_void_p), "ppDevices")),
                     COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_uint, "dataFlow"), (["in"], c_uint, "role"),
                               (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint"))]

    enum = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IMMDeviceEnumerator,
                                     comtypes.CLSCTX_INPROC_SERVER)
    dev = enum.GetDefaultAudioEndpoint(0, 1)  # eRender, eMultimedia
    unk = dev.Activate(ctypes.byref(IAudioMeterInformation._iid_), comtypes.CLSCTX_ALL, None)
    return unk.QueryInterface(IAudioMeterInformation)


class OutputMeter:
    """Samples the speaker peak 5 times a second while the wake word listens; playing() looks at
    the last 2 seconds (a sentence in a video has short gaps)."""

    def __init__(self, window_s: float = 2.0, every_s: float = 0.2):
        self.peaks: deque = deque(maxlen=max(1, int(window_s / every_s)))
        self.every = every_s
        self._stop = threading.Event()
        self._thread = None
        self.error = ""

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
        meter, made_at = None, 0.0
        while not self._stop.wait(self.every):
            try:
                if meter is None or time.monotonic() - made_at > 60:  # follow a changed default device
                    meter, made_at = _make_meter(), time.monotonic()
                self.peaks.append(float(meter.GetPeakValue()))
            except Exception as e:  # noqa: BLE001 - no audio device etc.: no gate
                self.error = str(e) or type(e).__name__
                meter = None
                self.peaks.append(0.0)

    def playing(self) -> bool:
        return media_playing(list(self.peaks))
