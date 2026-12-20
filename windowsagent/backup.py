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
    return e.status == 429 or e.status >= 500 or (e.status == 0 and e.type == "connection_error")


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
