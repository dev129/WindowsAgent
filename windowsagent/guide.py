"""0.10 guide mode (idea from Freefall): "how do I…" about the screen or an app gets arrows and
labels drawn on the screen plus the steps in words. Friday never acts in this mode."""
from __future__ import annotations

import re

from .ask import _DESK

TOOLS = {"list_windows", "read_screen", "look_at_screen", "draw_on_screen", "clear_drawing", "wait",
         "ask_user", "finish"}

_HOW = re.compile(
    r"\b(kaise\s+(karu|karun|karoon|karte|karti|kare|karein|karen|kiya\s+jata|hota|banau|banaun|banate|banaye|"
    r"badlu|badlun|badalte|lagau|lagaun|lagate|kholu|kholun|kholte|chalu|dhundu|dhundhu|dhoondhu|nikalu|"
    r"hatau|hataun|hatate|bhejun|bheju|bhejte|set\s+karu|set\s+karte|use\s+karu|use\s+karte)|"
    r"how\s+(do|can|should)\s+i|how\s+to|where\s+(is|are|do\s+i|can\s+i)|kahan\s+(hai|hain|milega|milta|milegi|"
    r"milti|par\s+hai|pe\s+hai)|kaha\s+(hai|milega)|show\s+me\s+(where|how)|guide\s+me|sikhao|sikha\s+do|"
    r"dikhao\s+kahan|batao\s+kahan|samjhao\s+kaise)\b", re.I)
_DO_IT = re.compile(r"\b(kar\s+do|kardo|kar\s+dijiye|karo\s+na|kar\s+ke\s+dikhao|karke\s+dikhao|do\s+it|for\s+me|"
                    r"mere\s+liye\s+kar|khud\s+kar|tum\s+kar)\b", re.I)
_FORCE = re.compile(r"^\s*(guide|sikhao|dikhao)\s*[:\-]\s*", re.I)

RULE = ("GUIDE MODE: the user wants to learn how to do this themselves. Never act: you have only reading and "
        "drawing tools. Read the window, then draw_on_screen numbered labels or arrows (\"1\", \"2\"…) on the exact "
        "elements for the next 1-3 steps, and finish with those steps in words, short. If the thing isn't on this "
        "screen, say what to open first and mark the closest starting point.")


def is_guide_ask(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > 400:
        return False
    if _FORCE.match(t):
        return True
    if _DO_IT.search(t):
        return False
    return bool(_HOW.search(t)) and bool(_DESK.search(t))


def strip_force(text: str) -> str:
    return _FORCE.sub("", text or "", count=1).strip()
