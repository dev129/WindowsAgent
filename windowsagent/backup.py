"""Model backup chain (0.9, OpenUltron's router idea, cut down to what fits his rules).
Desktop tasks: his Gemini model -> a second Gemini model (its own free quota) -> Ollama, only if
Ollama is installed and has the model. NVIDIA is never used for desktop tasks (his option B).
Pure helpers; the switching itself is in agent.AgentLoop._create."""
from __future__ import annotations

from .llm import ApiError

BACKUP_GEMINI = "gemini-3.8-flash"


def should_fall_back(e: ApiError) -> bool:
    """Limits, server trouble and network trouble move to the next model. A bad key, a refused
    request or a missing key do not (another model would fail the same way or hide the real problem)."""
    if e.type in ("no_api_key",):
        return False
    return e.status == 429 or e.status >= 500 or (e.status == 0 and e.type in ("connection_error", "timeout"))


# 1.0.1: a model that just failed with busy / limit / timeout is skipped for a while, so the next
# tasks start on the backup straight away instead of waiting on it again.
BUSY_FOR_S = 600.0
LAST_TRY_S = 60.0  # 1.0.2: the last model left gets at least this long: a slow answer beats none


def last_try_limit(limit: float) -> float:
    """Time limit for the last model in the chain (nothing left to fall back to)."""
    limit = float(limit or 0)
    return limit if limit <= 0 else max(limit, LAST_TRY_S)
_busy_until: dict[str, float] = {}


def mark_busy(model: str, now: float, for_s: float = BUSY_FOR_S) -> None:
    if model:
        _busy_until[model.strip()] = now + for_s


def is_busy(model: str, now: float) -> bool:
    t = _busy_until.get((model or "").strip())
    if t is None:
        return False
    if now >= t:
        _busy_until.pop(model.strip(), None)
        return False
    return True


def clear_busy() -> None:
    _busy_until.clear()


def reason(e: ApiError) -> str:
    """His words for why the model was left (shown in the chat)."""
    if e.status == 429:
        return "limit poori ho gayi"
    if e.status >= 500:
        return "server busy hai"
    if e.type == "timeout":
        return "jawab time pe nahi aaya"
    return "net nahi mil raha"


def strip_gemini_parts(messages: list[dict]) -> int:
    """Before another model continues a task: drop Gemini's verbatim parts (thought signatures are
    tied to the model that made them). In place; returns how many were dropped."""
    n = 0
    for m in messages:
        c = m.get("content")
        if not isinstance(c, list):
            continue
        keep = []
        for b in c:
            if b.get("type") == "gemini_part":
                n += 1
                continue
            if "_gpart" in b:
                b.pop("_gpart", None)
                n += 1
            keep.append(b)
        m["content"] = keep
    return n


def chain(provider: str, model: str, backup_model: str, ollama_ready: bool, enabled: bool) -> list[str]:
    """Names of the backups to try after `provider`, in order."""
    if not enabled or provider != "gemini":
        return []
    out = []
    if backup_model and backup_model.strip() != model.strip():
        out.append("gemini-backup")
    if ollama_ready:
        out.append("ollama")
    return out
