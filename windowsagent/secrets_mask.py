"""Secret masking (0.9, OpenUltron idea): before any text goes to a cloud model, things that should
never leave the laptop are swapped for a label. Pure, so it is tested on Linux.

Hidden: API keys and tokens, card numbers (Luhn-checked), Aadhaar numbers, PAN, bank account and
IFSC next to their words, OTPs and verification codes next to their words, passwords and PINs after
their words, and private-key blocks. Ordinary numbers (phone numbers, prices, dates) stay."""
from __future__ import annotations

import re

_KEYS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{30,}"), "[hidden key]"),
    (re.compile(r"\bsk-(?:ant-|proj-)?[0-9A-Za-z_\-]{16,}"), "[hidden key]"),
    (re.compile(r"\bnvapi-[0-9A-Za-z_\-]{20,}"), "[hidden key]"),
    (re.compile(r"\bgh[pousr]_[0-9A-Za-z]{30,}"), "[hidden key]"),
    (re.compile(r"\bya29\.[0-9A-Za-z_\-\.]{20,}"), "[hidden token]"),
    (re.compile(r"\b1//[0-9A-Za-z_\-]{20,}"), "[hidden token]"),
    (re.compile(r"\bGOCSPX-[0-9A-Za-z_\-]{10,}"), "[hidden key]"),
    (re.compile(r"\b\d{8,10}:[0-9A-Za-z_\-]{30,}"), "[hidden bot token]"),  # Telegram bot token
    (re.compile(r"(?i)\bbearer\s+[0-9A-Za-z_\-\.=]{16,}"), "Bearer [hidden token]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[hidden private key]"),
]
_AFTER_WORD = [
    # word, then up to a few joiners, then the secret
    (re.compile(r"(?i)\b(password|passwd|pwd|passcode|pass\s*word|pin|mpin|upi\s*pin|cvv|cvc)\b(?!\s*code)(\s*(?:is|hai|:|=|-)?\s*)(\S{3,64})"),
     "[hidden]"),
    (re.compile(r"(?i)\b(otp|one[\s-]time\s+(?:password|code)|verification\s+code|security\s+code|login\s+code|"
                r"auth(?:entication)?\s+code|(?<!pin )(?<!postal )code)\b(\s*(?:is|hai|:|=|-)?\s*)(\d{4,8})\b"), "[hidden code]"),
    (re.compile(r"(?i)\b(?:a/?c|account)\s*(?:no\.?|number|num)?\s*(?:is|:|-)?\s*(\d{9,18})\b"), None),
    (re.compile(r"(?i)\b(api[\s_-]?key|secret|token|client[\s_-]?secret)\b(\s*(?:is|hai|:|=|-)?\s*)([0-9A-Za-z_\-\.]{12,})"),
     "[hidden]"),
]
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
_AADHAAR = re.compile(r"\b[2-9]\d{3}[ \-]?\d{4}[ \-]?\d{4}\b")
_CARDISH = re.compile(r"\b(?:\d[ \-]?){12,18}\d\b")


def luhn_ok(digits: str) -> bool:
    d = [int(c) for c in digits if c.isdigit()]
    if not 13 <= len(d) <= 19:
        return False
    total = 0
    for i, n in enumerate(reversed(d)):
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _verhoeff_ok(num: str) -> bool:
    d = ((0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5), (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
         (3, 4, 0, 1, 2, 8, 9, 5, 6, 7), (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
         (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3), (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
         (9, 8, 7, 6, 5, 4, 3, 2, 1, 0))
    p = ((0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4), (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
         (8, 9, 1, 6, 0, 4, 3, 5, 2, 7), (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
         (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8))
    c = 0
    for i, ch in enumerate(reversed(num)):
        c = d[c][p[i % 8][int(ch)]]
    return c == 0


def mask(text: str) -> tuple[str, int]:
    """Returns (masked text, how many things were hidden)."""
    if not text:
        return text or "", 0
    n = 0
    out = text

    def sub(rx, rep, s):
        nonlocal n
        s2, k = rx.subn(rep, s)
        n += k
        return s2

    for rx, rep in _KEYS:
        out = sub(rx, rep, out)
    for rx, rep in _AFTER_WORD:
        if rep is None:  # account number: keep the words, hide the number
            def acct(m):
                return m.group(0).replace(m.group(1), "[hidden account no.]")
            out, k = rx.subn(acct, out)
            n += k
        else:
            out, k = rx.subn(lambda m, r=rep: m.group(1) + m.group(2) + r, out)
            n += k

    def card(m):
        nonlocal n
        raw = m.group(0)
        if luhn_ok(raw):
            n += 1
            return "[hidden card no.]"
        return raw
    out = _CARDISH.sub(card, out)

    def aadhaar(m):
        nonlocal n
        digits = re.sub(r"\D", "", m.group(0))
        if len(digits) == 12 and _verhoeff_ok(digits):
            n += 1
            return "[hidden Aadhaar]"
        return m.group(0)
    out = _AADHAAR.sub(aadhaar, out)
    out = sub(_PAN, "[hidden PAN]", out)
    out = sub(_IFSC, "[hidden IFSC]", out)
    return out, n


def mask_text(text: str) -> str:
    return mask(text)[0]


def mask_body(body: dict) -> int:
    """Masks every text the agent is about to send (system stays: it is Friday's own). In place; returns count."""
    total = 0
    for m in body.get("messages") or []:
        c = m.get("content")
        if isinstance(c, str):
            m["content"], k = mask(c)
            total += k
            continue
        for b in c or []:
            total += _mask_block(b)
    return total


def _mask_block(b: dict) -> int:
    t = b.get("type")
    k = 0
    if t == "text" and isinstance(b.get("text"), str):
        b["text"], k = mask(b["text"])
    elif t == "tool_result":
        c = b.get("content")
        if isinstance(c, str):
            b["content"], k = mask(c)
        else:
            for cb in c or []:
                k += _mask_block(cb)
    return k
