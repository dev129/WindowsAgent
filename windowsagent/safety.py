"""L2: the safety gate. Pure Python, no Windows imports, so it is unit-tested on any OS.

Everything the model sees goes through mask_secrets() and classify(); every action it asks for
goes through check_type() / confirmation_for(). None of this depends on the model obeying.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable
from urllib.parse import urlsplit

if TYPE_CHECKING:  # pragma: no cover
    from .screen import Screen, UiElement

SAFE, SOFT, HARD = "safe", "soft", "hard"


@dataclass(frozen=True)
class Verdict:
    level: str  # SAFE / SOFT (you may override) / HARD (never sent, no override)
    category: str = ""
    reason: str = ""

    @property
    def sensitive(self) -> bool:
        return self.level != SAFE


SAFE_VERDICT = Verdict(SAFE)

# ---- 1. Apps that are always hand-off (password managers, credential prompts, this app) ----

HARD_PROCESSES = {
    "keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "lastpass.exe",
    "dashlane.exe", "nordpass.exe", "enpass.exe", "roboform.exe", "proton pass.exe",
    "credentialuibroker.exe", "consent.exe", "logonui.exe", "lockapp.exe",
    "authy desktop.exe", "winauth.exe",
}
HARD_TITLE_WORDS = re.compile(
    r"(windows security|credential manager|enter (your )?credentials|keepass|bitwarden|1password|"
    r"lastpass|password manager)", re.I)


def is_hard_process(process_name: str) -> bool:
    return (process_name or "").lower() in HARD_PROCESSES


# ---- 2. Banking / payment / wallet sites (browser) ----

HARD_DOMAINS = {
    # banks (India + common)
    "onlinesbi.sbi", "onlinesbi.com", "sbi.co.in", "retail.onlinesbi.sbi", "hdfcbank.com",
    "netbanking.hdfcbank.com", "icicibank.com", "axisbank.com", "omni.axisbank.co.in",
    "kotak.com", "kotak811.com", "bankofbaroda.in", "pnbindia.in", "netpnb.com", "canarabank.com",
    "unionbankofindia.co.in", "idfcfirstbank.com", "indusind.com", "yesbank.in", "federalbank.co.in",
    "rblbank.com", "aubank.in", "idbibank.in", "bankofindia.co.in", "iob.in", "indianbank.in",
    "centralbankofindia.co.in", "ucobank.com", "sc.com", "citibank.co.in", "hsbc.co.in",
    # payment gateways / wallets / UPI
    "razorpay.com", "api.razorpay.com", "checkout.razorpay.com", "payu.in", "secure.payu.in",
    "paytm.com", "securegw.paytm.in", "paytmbank.com", "phonepe.com", "mercury.phonepe.com",
    "ccavenue.com", "billdesk.com", "pgi.billdesk.com", "cashfree.com", "juspay.in",
    "instamojo.com", "paypal.com", "checkout.stripe.com", "pay.google.com", "payments.google.com",
    "amazonpay.in", "mobikwik.com", "freecharge.in", "cred.club", "npci.org.in", "bhimupi.org.in",
    "irctcipay.com", "wallet.irctc.co.in",
    # brokers
    "kite.zerodha.com", "console.zerodha.com", "groww.in", "upstox.com", "angelone.in",
    # password manager web vaults
    "vault.bitwarden.com", "my.1password.com", "lastpass.com",
}
HOST_WORDS = ("bank", "netbanking", "upi", "wallet", "payment", "checkout")


def host_of(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "https://" + u
    try:
        return (urlsplit(u).hostname or "").lower().strip(".")
    except ValueError:
        return ""


def is_hard_host(host: str, extra: Iterable[str] = ()) -> bool:
    h = (host or "").lower().strip(".")
    if not h:
        return False
    domains = HARD_DOMAINS | {e.lower().strip().strip(".") for e in extra if e and e.strip()}
    for d in domains:
        if h == d or h.endswith("." + d):
            return True
    labels = h.split(".")[:-1] or h.split(".")  # ignore the TLD
    for seg in labels:
        if any(w in seg for w in HOST_WORDS):
            return True
        if seg.startswith("pay") or seg.endswith("pay"):
            return True
    return False


# ---- 3. Secret input fields ----

SECRET_FIELD = re.compile(
    r"(otp|one.?time|\bpin\b|mpin|m-pin|upi.?pin|passcode|password|passwd|pass.?word|"
    r"cvv|cvc|card.?(number|no)|expiry|valid.?(thru|till)|aadha+r|\bpan\b|"
    r"account.?(number|no)|ifsc|security.?code|verification.?code|secret|"
    r"ओटीपी|पिन|पासवर्ड)", re.I)


def is_secret_field(is_password: bool, editable: bool, label_for_check: str) -> bool:
    if is_password:
        return True
    if not editable:
        return False
    return bool(SECRET_FIELD.search(label_for_check or ""))


# ---- 4. Masking secret-looking text ----

CARD_LIKE = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
AADHAAR_LIKE = re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b")
CODE_CONTEXT = re.compile(r"(otp|code|pin|verification|passcode|ओटीपी)", re.I)
SHORT_CODE = re.compile(r"\b\d{4,8}\b")


# API keys and tokens with well-known shapes (Google, OpenAI/Anthropic, GitHub, Slack, AWS, JWT, Bearer).
API_KEY_LIKE = re.compile(
    r"(AIza[0-9A-Za-z_\-]{30,}|\bsk-[A-Za-z0-9_\-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"
    r"|\bxox[abposr]-[A-Za-z0-9\-]{10,}|\bAKIA[0-9A-Z]{16}\b|\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]+"
    r"|(?i:bearer)\s+[A-Za-z0-9._\-]{20,}|\bnvapi-[A-Za-z0-9_\-]{20,})")


def mask_secrets(text: str) -> str:
    t = API_KEY_LIKE.sub("[key hidden]", text or "")
    t = CARD_LIKE.sub("[number hidden]", t)
    t = AADHAAR_LIKE.sub("[number hidden]", t)
    if CODE_CONTEXT.search(t):
        t = SHORT_CODE.sub("••••", t)
    return t


# ---- 5. Window classification ----

PAYMENT_WORDS = re.compile(
    r"(enter (your )?(upi )?pin|upi pin|\bcvv\b|card number|saved cards|net ?banking|"
    r"choose (a )?payment|select (a )?payment|payment (method|option)s?|pay ₹|pay rs|pay inr|"
    r"proceed to pay|pay now|pay securely|complete payment|make payment|"
    r"भुगतान|पेमेंट)", re.I)
LOGIN_WORDS = re.compile(
    r"(sign in|log ?in|enter (the )?otp|verify otp|enter (the )?code|verification code|"
    r"forgot password|mobile number to continue|लॉग ?इन)", re.I)


def classify(screen: "Screen", extra_hard_sites: Iterable[str] = ()) -> Verdict:
    app = screen.app_label or screen.process or "this app"
    if screen.own_app:
        return Verdict(HARD, "agent window", "WindowsAgent's own window")
    if is_hard_process(screen.process) or HARD_TITLE_WORDS.search(screen.title or ""):
        return Verdict(HARD, "password/secure app", f"{app} is a password or credential window")
    if screen.url and is_hard_host(host_of(screen.url), extra_hard_sites):
        return Verdict(HARD, "money site", f"banking/payment site {host_of(screen.url)}")
    if screen.has_password_field:
        return Verdict(HARD, "login", "password field on screen")
    if screen.has_secret_field:
        return Verdict(HARD, "secret field", "OTP / PIN / card field on screen")
    raw = screen.raw_text
    if PAYMENT_WORDS.search(raw):
        return Verdict(SOFT, "payment", f"payment screen in {app}")
    if screen.has_editable and LOGIN_WORDS.search(raw):
        return Verdict(SOFT, "login", f"login screen in {app}")
    return SAFE_VERDICT


# ---- 6. Action checks ----

def check_type(el: "UiElement") -> str | None:
    """Error message if the agent must not type into this element, else None."""
    if el.is_password or el.is_secret:
        return (f"Refused: element {el.id} is a password/OTP/PIN/card field. "
                "The user types these themselves. Use handoff_to_user.")
    if not el.editable:
        return f"Element {el.id} is not a text field. Click a text field first, or use element_id 0 for the focused field."
    return None


FINAL_ACTION = re.compile(
    r"(\bpay\b|place order|order now|buy now|\bbuy\b|\bbook\b|book now|confirm|\bsend\b|"
    r"\bsubmit\b|\bdelete\b|\bremove\b|\bpost\b|transfer|checkout|check out|subscribe|"
    r"purchase|\bcall\b|\baccept\b|\bagree\b|publish|uninstall|sign out|log ?out|"
    r"cancel (order|booking|ride|subscription)|empty (recycle )?bin|format|reset|"
    r"भेजें|भुगतान करें|बुक करें)", re.I)

MESSAGE_FIELD = re.compile(r"(message|reply|comment|post|tweet|chat|caption|compose|सन्देश|संदेश)", re.I)

# Keys that submit or send when pressed in a message box / on a focused button.
SUBMIT_KEYS = {"enter", "ctrl+enter", "shift+enter", "alt+s", "ctrl+shift+enter"}


def confirmation_for(label: str) -> str | None:
    m = FINAL_ACTION.search(label or "")
    return m.group(0).strip() if m else None


def is_message_field(label: str) -> bool:
    return bool(MESSAGE_FIELD.search(label or ""))
