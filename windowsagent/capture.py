"""Screenshot of the target window only (off by default; turn on in Settings).
Called only after the safety gate said the window is safe. WindowsAgent's own windows are
excluded from capture by Windows (display affinity), so the chat never ends up in a screenshot."""
from __future__ import annotations

import base64
import io

from .screen import Screen


def capture_window(screen: Screen, quality: int = 70) -> str | None:
    try:
        import mss
        from PIL import Image
    except Exception:
        return None
    l, t, r, b = screen.rect
    if r - l < 10 or b - t < 10:
        return None
    try:
        with mss.mss() as sct:
            shot = sct.grab({"left": l, "top": t, "width": r - l, "height": b - t})
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    except Exception:
        return None
    vw, vh = screen.view_size
    if (vw, vh) != img.size and vw > 0 and vh > 0:
        img = img.resize((vw, vh), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii")
