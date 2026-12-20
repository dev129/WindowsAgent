"""CPU, RAM, disk and battery for the HUD's System panel (0.9). Windows calls through ctypes, no
extra package. cpu_percent() is pure (two GetSystemTimes samples)."""
from __future__ import annotations

import ctypes
import os
import shutil
import sys


def cpu_percent(prev: tuple[int, int, int] | None, cur: tuple[int, int, int]) -> float | None:
    """(idle, kernel, user) times; kernel includes idle on Windows."""
    if prev is None:
        return None
    di, dk, du = (c - p for c, p in zip(cur, prev))
    total = dk + du
    if total <= 0:
        return None
    return max(0.0, min(100.0, 100.0 * (total - di) / total))


def fmt_gb(b: float) -> str:
    return f"{b / 1024 ** 3:.1f} GB"


class Sampler:
    def __init__(self):
        self.prev = None

    def times(self):  # pragma: no cover - Windows
        from ctypes import wintypes

        class FT(ctypes.Structure):
            _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]
        i, k, u = FT(), FT(), FT()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u)):
            return None
        return tuple((x.hi << 32) | x.lo for x in (i, k, u))

    def memory(self):  # pragma: no cover - Windows
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return None
        return m.ullTotalPhys - m.ullAvailPhys, m.ullTotalPhys

    def sample(self, battery=None) -> dict:
        out = {"cpu": None, "ram_pct": None, "ram_text": "", "disk_pct": None, "bat": None, "charging": False}
        if sys.platform != "win32":
            return out
        try:
            cur = self.times()
            if cur:
                out["cpu"] = cpu_percent(self.prev, cur)
                self.prev = cur
        except Exception:
            pass
        try:
            m = self.memory()
            if m:
                used, total = m
                out["ram_pct"], out["ram_text"] = 100.0 * used / total, fmt_gb(used)
        except Exception:
            pass
        try:
            d = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
            out["disk_pct"] = 100.0 * d.used / d.total
        except Exception:
            pass
        try:
            b = battery() if battery else None
            if b:
                out["bat"], out["charging"] = b[0], b[1]
        except Exception:
            pass
        return out
