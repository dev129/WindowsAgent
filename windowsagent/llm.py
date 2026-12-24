"""Model clients. Requests and responses use the Claude Messages API shape (system, tools, messages
with text / image / tool_use / tool_result blocks; stop_reason; usage), so the agent loop and the
safety gate are the same for every provider. GeminiClient translates to and from generateContent.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

CLAUDE_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ApiError(Exception):
    def __init__(self, status: int, type_: str, message: str):
        super().__init__(message)
        self.status = status
        self.type = type_


class Cancelled(Exception):
    pass


class LlmClient:
    name = "model"

    def create_message(self, body: dict) -> dict:  # pragma: no cover - interface
        raise NotImplementedError

    def cancel(self) -> None:  # pragma: no cover - interface
        pass


# ---------------------------------------------------------------------------------------- Claude

class ClaudeClient(LlmClient):
    """Claude through the official anthropic SDK (beta messages for the refusal fallback)."""

    name = "Claude"

    def __init__(self, api_key: Callable[[], str | None]):
        self._key = api_key
        self._client = None
        self._client_key = None
        self._cancelled = False
        self._lock = threading.Lock()

    def _get(self):
        import anthropic  # imported lazily: big package, only needed for Claude

        key = self._key()
        if not key:
            raise ApiError(0, "no_api_key", "Add your Claude API key in Settings first.")
        with self._lock:
            if self._client is None or self._client_key != key:
                self._client = anthropic.Anthropic(api_key=key, max_retries=3, timeout=180.0)
                self._client_key = key
            return self._client

    def cancel(self) -> None:
        self._cancelled = True
        with self._lock:
            c, self._client = self._client, None
        if c is not None:
            try:
                c.close()  # aborts an in-flight request
            except Exception:
                pass

    def create_message(self, body: dict) -> dict:
        import anthropic

        self._cancelled = False
        client = self._get()
        try:
            resp = client.beta.messages.create(betas=[CLAUDE_FALLBACK_BETA], **body)
        except anthropic.AuthenticationError as e:
            raise ApiError(401, "authentication_error", str(e)) from e
        except anthropic.PermissionDeniedError as e:
            raise ApiError(403, "permission_error", str(e)) from e
        except anthropic.RateLimitError as e:
            raise ApiError(429, "rate_limit_error", str(e)) from e
        except anthropic.BadRequestError as e:
            raise ApiError(400, "invalid_request_error", _sdk_message(e)) from e
        except anthropic.APIStatusError as e:
            raise ApiError(e.status_code, "api_error", _sdk_message(e)) from e
        except anthropic.APIConnectionError as e:
            if self._cancelled:
                raise Cancelled() from e
            raise ApiError(0, "connection_error", "Could not reach api.anthropic.com. Check the internet connection.") from e
        if self._cancelled:
            raise Cancelled()
        return resp.to_dict()


def _sdk_message(e) -> str:
    try:
        body = e.body or {}
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
    except Exception:
        pass
    return str(e)


# ---------------------------------------------------------------------------------------- Gemini

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
# Google's documented placeholder for function calls Gemini didn't generate itself.
DUMMY_SIGNATURE = "context_engineering_is_the_way_to_go"
REFUSAL_REASONS = {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY"}


class GeminiClient(LlmClient):
    """Gemini generateContent REST behind the Claude-shaped interface (port of PhoneAgent's GeminiClient).

    Each Gemini part the model returns is kept verbatim under "_gpart" on the block made from it and
    sent back unchanged, so thought signatures (required for Gemini 3 function calling) survive.
    """

    name = "Gemini"
    MAX_ATTEMPTS = 3

    def __init__(self, api_key: Callable[[], str | None], model: Callable[[], str], effort: Callable[[], str],
                 post: Callable | None = None, deadline: Callable[[], float] | None = None,
                 fail_fast: Callable[[], bool] | None = None, stopped: Callable[[], bool] | None = None):
        self._key = api_key
        self._model = model
        self._effort = effort
        self._post = post or self._http_post
        self.skip_thinking_config = False
        self.minimal_rejected = False  # 1.0.1: model said no to "minimal"; use "low" from then on
        self._synthetic_ids = 0
        self._cancelled = False
        # 1.0.1: one call never runs longer than this (seconds); 0 or None = no limit (old behaviour)
        self._deadline = deadline or (lambda: 0.0)
        # 1.0.1: True when a backup model is waiting, so a busy/limit/timeout error is raised at once
        # instead of retrying the same overloaded model
        self._fail_fast = fail_fast or (lambda: False)
        self._stopped = stopped or (lambda: False)  # 1.0.1: the agent's own Stop, never reset by a new call
        self._io_timeout = 180.0

    def _halted(self) -> bool:
        if self._cancelled:
            return True
        try:
            return bool(self._stopped())
        except Exception:  # noqa: BLE001
            return False

    def cancel(self) -> None:
        self._cancelled = True

    def _level(self) -> str:
        level = {"minimal": "minimal", "low": "low", "medium": "medium"}.get(self._effort(), "high")
        return "low" if level == "minimal" and self.minimal_rejected else level

    def _sleep_unless_cancelled(self, seconds: float) -> bool:
        """Sleeps in small steps; True if Stop was pressed meanwhile (1.0.1: Stop works during waits)."""
        steps = max(1, int(round(seconds / 0.1)))
        for _ in range(steps):
            if self._halted():
                return True
            time.sleep(seconds / steps)
        return self._halted()

    def _post_within(self, model: str, key: str, req: dict, end: float | None):
        """Runs one HTTP post in a helper thread and waits for it, checking Stop every 0.1 s, so Stop
        and the time limit work even while the socket is blocked (1.0.1)."""
        if end is None:
            return self._post(model, key, req)
        left = end - time.monotonic()
        if left <= 0:
            raise ApiError(0, "timeout", f"Gemini ({model}) did not answer in time")
        self._io_timeout = max(1.0, left)
        box: dict = {}
        done = threading.Event()

        def run():
            try:
                box["r"] = self._post(model, key, req)
            except BaseException as e:  # handed to the waiting thread
                box["e"] = e
            finally:
                done.set()
        threading.Thread(target=run, name="gemini-call", daemon=True).start()
        while not done.wait(0.1):
            if self._halted():
                raise Cancelled()
            if time.monotonic() >= end:
                raise ApiError(0, "timeout", f"Gemini ({model}) did not answer in {self._deadline():.0f} s")
        if "e" in box:
            raise box["e"]
        return box["r"]

    def create_message(self, body: dict) -> dict:
        key = self._key()
        if not key:
            raise ApiError(0, "no_api_key", "Add your Gemini API key in Settings first.")
        self._cancelled = False
        model = self._model()
        limit = float(self._deadline() or 0)
        end = time.monotonic() + limit if limit > 0 else None
        fast = bool(self._fail_fast())
        malformed = 0
        attempt = 0
        while True:
            if self._halted():
                raise Cancelled()
            attempt += 1
            req = self.to_gemini(body)
            code, text, retry_after = self._post_within(model, key, req, end)
            if self._halted():
                raise Cancelled()
            if 200 <= code < 300:
                g = json.loads(text)
                finish = ((g.get("candidates") or [{}])[0] or {}).get("finishReason", "")
                if finish == "MALFORMED_FUNCTION_CALL" and malformed < 1:
                    malformed += 1
                    continue
                return self.from_gemini(g)
            try:
                err = json.loads(text).get("error") or {}
            except (ValueError, AttributeError):
                err = {}
            status = err.get("status") or f"http_{code}"
            msg = err.get("message") or text[:300]
            if code == 400 and "thinking" in msg.lower():
                if self._level() == "minimal" and not self.minimal_rejected:
                    self.minimal_rejected = True  # 1.0.1: try "low" before dropping thinking levels
                    attempt -= 1
                    continue
                if not self.skip_thinking_config:
                    self.skip_thinking_config = True  # model has no thinking levels; retry without
                    attempt -= 1
                    continue
            if (code == 429 or code >= 500) and attempt < self.MAX_ATTEMPTS and not fast:
                wait = min(40.0, max(1.0, _retry_delay(err) or _to_float(retry_after) or 3.0 * attempt))
                if end is not None and time.monotonic() + wait >= end:
                    raise ApiError(code, status, ("Gemini rate limit or free quota used up: " if code == 429 else "")
                                   + msg)
                if self._sleep_unless_cancelled(wait):
                    raise Cancelled()
                continue
            if code == 429:
                msg = "Gemini rate limit or free quota used up: " + msg
            raise ApiError(code, status, msg)

    def _http_post(self, model: str, key: str, req: dict):
        url = f"{GEMINI_BASE}/{urllib.parse.quote(model, safe='')}:generateContent"
        data = json.dumps(req).encode("utf-8")
        tries = 1 if self._fail_fast() else self.MAX_ATTEMPTS
        for io_attempt in range(1, tries + 1):
            r = urllib.request.Request(url, data=data, method="POST",
                                       headers={"content-type": "application/json", "x-goog-api-key": key})
            try:
                with urllib.request.urlopen(r, timeout=self._io_timeout) as resp:
                    return resp.status, resp.read().decode("utf-8"), resp.headers.get("retry-after")
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode("utf-8", "replace"), e.headers.get("retry-after")
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if io_attempt < tries and not self._cancelled:
                    time.sleep(1.5 * io_attempt)
                    continue
                raise ApiError(0, "connection_error", f"Could not reach Gemini: {e}") from e
        raise ApiError(0, "connection_error", "Could not reach Gemini")

    # ---- Claude shape -> Gemini ----

    def to_gemini(self, body: dict) -> dict:
        out: dict = {}
        sys = body.get("system")
        if isinstance(sys, list):
            sys = "\n".join(b.get("text", "") for b in sys)
        if sys and sys.strip():
            out["systemInstruction"] = {"parts": [{"text": sys.strip()}]}

        tools = body.get("tools")
        if tools:
            decls = []
            for t in tools:
                d = {"name": t["name"], "description": t.get("description", "")}
                schema = t.get("input_schema") or {}
                if schema.get("properties"):
                    d["parameters"] = _clean_schema(schema)
                decls.append(d)
            out["tools"] = [{"functionDeclarations": decls}]
            out["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}

        gen: dict = {"maxOutputTokens": 8192}
        if not self.skip_thinking_config:
            gen["thinkingConfig"] = {"thinkingLevel": self._level()}
        out["generationConfig"] = gen

        calls: dict[str, tuple[str, bool]] = {}
        contents = []
        for m in body.get("messages", []):
            blocks = m.get("content")
            parts = []
            if m.get("role") == "assistant":
                for b in blocks if isinstance(blocks, list) else []:
                    if b.get("type") == "tool_use":
                        calls[b["id"]] = (b["name"], bool(b.get("_gemini_id")))
                    raw = b.get("_gpart")
                    if raw is not None:
                        parts.append(raw)
                    elif b.get("type") == "text":
                        parts.append({"text": b.get("text", "")})
                    elif b.get("type") == "tool_use":
                        parts.append({"functionCall": {"name": b["name"], "args": b.get("input") or {}},
                                      "thoughtSignature": DUMMY_SIGNATURE})
                if parts:
                    contents.append({"role": "model", "parts": parts})
            else:
                images = []
                if isinstance(blocks, str):
                    parts.append({"text": blocks})
                else:
                    for b in blocks or []:
                        t = b.get("type")
                        if t == "text":
                            parts.append({"text": b.get("text", "")})
                        elif t == "image":
                            images.append(_inline(b))
                        elif t == "tool_result":
                            tid = b["tool_use_id"]
                            name, had_id = calls.get(tid, ("unknown", False))
                            txt = []
                            c = b.get("content")
                            if isinstance(c, str):
                                txt.append(c)
                            elif isinstance(c, list):
                                for cb in c:
                                    if cb.get("type") == "text":
                                        txt.append(cb.get("text", ""))
                                    elif cb.get("type") == "image":
                                        images.append(_inline(cb))
                            resp = {("error" if b.get("is_error") else "result"): "\n".join(txt).strip()}
                            fr = {"name": name, "response": resp}
                            if had_id:
                                fr["id"] = tid
                            parts.append({"functionResponse": fr})
                parts.extend(images)
                if parts:
                    contents.append({"role": "user", "parts": parts})
        out["contents"] = contents
        return out

    # ---- Gemini -> Claude shape ----

    def from_gemini(self, g: dict) -> dict:
        content = []
        cands = g.get("candidates") or []
        cand = cands[0] if cands else None
        saw_call = False
        for p in ((cand or {}).get("content") or {}).get("parts") or []:
            fc = p.get("functionCall")
            if fc is not None:
                saw_call = True
                has_id = bool(fc.get("id"))
                if has_id:
                    cid = fc["id"]
                else:
                    self._synthetic_ids += 1
                    cid = f"gcall_{self._synthetic_ids}"
                content.append({"type": "tool_use", "id": cid, "name": fc.get("name", ""),
                                "input": fc.get("args") or {}, "_gemini_id": has_id, "_gpart": p})
            elif "text" in p and not p.get("thought"):
                content.append({"type": "text", "text": p.get("text", ""), "_gpart": p})
            else:
                content.append({"type": "gemini_part", "_gpart": p})
        finish = (cand or {}).get("finishReason", "")
        blocked = cand is None and "blockReason" in (g.get("promptFeedback") or {})
        if blocked or finish in REFUSAL_REASONS:
            stop = "refusal"
        elif finish == "MAX_TOKENS":
            stop = "max_tokens"
        elif saw_call:
            stop = "tool_use"
        else:
            stop = "end_turn"
        usage = {}
        u = g.get("usageMetadata")
        if u:
            cached = int(u.get("cachedContentTokenCount", 0))
            usage = {"input_tokens": max(0, int(u.get("promptTokenCount", 0)) - cached),
                     "cache_read_input_tokens": cached,
                     "output_tokens": int(u.get("candidatesTokenCount", 0)) + int(u.get("thoughtsTokenCount", 0))}
        return {"content": content, "stop_reason": stop, "usage": usage}


def _inline(image_block: dict) -> dict:
    src = image_block["source"]
    return {"inlineData": {"mimeType": src.get("media_type", "image/jpeg"), "data": src["data"]}}


def _clean_schema(s: dict) -> dict:
    """Gemini's `parameters` takes an OpenAPI subset: drop keywords it doesn't know."""
    out = {}
    for k, v in s.items():
        if k in ("additionalProperties", "strict", "$schema"):
            continue
        if k == "properties":
            out[k] = {pk: _clean_schema(pv) for pk, pv in v.items()}
        elif k == "items":
            out[k] = _clean_schema(v)
        else:
            out[k] = v
    return out


def _retry_delay(err: dict) -> float | None:
    for d in err.get("details") or []:
        v = str((d or {}).get("retryDelay", ""))
        if v.endswith("s"):
            return _to_float(v[:-1])
    return None


def _to_float(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------- local models (Ollama)

OLLAMA_DEFAULT_URL = "http://127.0.0.1:11434"
OLLAMA_SYSTEM_SUFFIX = (
    "\n\nYou are a small local model. Call exactly one tool per reply. Use element ids from the LATEST "
    "<screen> only. Keep any text you write to one short sentence.")


class OllamaClient(LlmClient):
    """A model running on this laptop through Ollama's native /api/chat (tool calling).
    Nothing leaves the laptop. History is trimmed hard because small GPUs/8 GB RAM mean a small
    context window: the task, the last few steps, and only the newest screen in full."""

    name = "Ollama"
    KEEP_MESSAGES = 6  # newest messages kept besides the first (task) message
    OLD_TEXT_CHARS = 300  # older tool results / screens are cut to this
    NEW_TEXT_CHARS = 14000  # newest screen (~4k tokens)

    def __init__(self, url: Callable[[], str], model: Callable[[], str], num_ctx: Callable[[], int],
                 post: Callable | None = None):
        self._url = url
        self._model = model
        self._num_ctx = num_ctx
        self._post = post or self._http_post
        self._cancelled = False
        self.no_think = True  # turned off if the model rejects the "think" flag
        self.no_images = False
        self._ids = 0

    def cancel(self) -> None:
        self._cancelled = True

    def create_message(self, body: dict) -> dict:
        self._cancelled = False
        model = self._model()
        for _ in range(3):
            if self._cancelled:
                raise Cancelled()
            req = self.to_ollama(body, model)
            code, text = self._post(req)
            if self._cancelled:
                raise Cancelled()
            if 200 <= code < 300:
                return self.from_ollama(json.loads(text))
            try:
                msg = str(json.loads(text).get("error") or text)
            except (ValueError, AttributeError):
                msg = text[:300]
            low = msg.lower()
            if "think" in low and self.no_think:
                self.no_think = False
                continue
            if ("image" in low or "vision" in low) and not self.no_images:
                self.no_images = True
                continue
            if code == 404 or "not found" in low:
                raise ApiError(404, "model_not_found",
                               f"Ollama has no model '{model}'. Open a terminal and run: ollama pull {model}")
            if "does not support tools" in low:
                raise ApiError(400, "no_tools", f"'{model}' can't call tools. Use a model with the tools tag, "
                                                "e.g. qwen3.5:4b or qwen3:8b.")
            raise ApiError(code, "ollama_error", f"Ollama: {msg}")
        raise ApiError(400, "ollama_error", "Ollama kept rejecting the request.")

    def _http_post(self, req: dict):
        url = (self._url() or OLLAMA_DEFAULT_URL).rstrip("/") + "/api/chat"
        r = urllib.request.Request(url, data=json.dumps(req).encode("utf-8"), method="POST",
                                   headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=600) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise ApiError(0, "connection_error",
                           "Can't reach Ollama on this laptop. Start the Ollama app (it sits in the tray), "
                           f"then try again. ({e})") from e

    # ---- Claude shape -> Ollama ----

    def to_ollama(self, body: dict, model: str) -> dict:
        sys_ = body.get("system")
        if isinstance(sys_, list):
            sys_ = "\n".join(b.get("text", "") for b in sys_)
        msgs: list[dict] = [{"role": "system", "content": (sys_ or "").strip() + OLLAMA_SYSTEM_SUFFIX}]
        src = body.get("messages", [])
        keep_from = max(1, len(src) - self.KEEP_MESSAGES)
        names: dict[str, str] = {}
        for i, m in enumerate(src):
            newest = i == len(src) - 1
            if i == 0 or i >= keep_from:
                msgs.extend(self._convert(m, names, newest, first=(i == 0)))
            else:
                for b in m.get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        names[b["id"]] = b["name"]
        # Ollama wants tool results right after the assistant turn that asked: if trimming cut the
        # assistant turn, turn orphan tool results into plain user text.
        fixed: list[dict] = []
        for m in msgs:
            if m["role"] == "tool" and not any(x["role"] == "assistant" and x.get("tool_calls") for x in fixed[-3:]):
                fixed.append({"role": "user", "content": f"(result of {m.get('tool_name', 'a tool')}) " + m["content"]})
            else:
                fixed.append(m)
        tools = []
        for t in body.get("tools") or []:
            schema = dict(t.get("input_schema") or {"type": "object", "properties": {}})
            tools.append({"type": "function", "function": {
                "name": t["name"], "description": t.get("description", ""), "parameters": _clean_schema(schema)}})
        req = {"model": model, "messages": fixed, "tools": tools, "stream": False, "keep_alive": "30m",
               "options": {"num_ctx": int(self._num_ctx() or 8192), "temperature": 0.2, "num_predict": 1024}}
        if self.no_think:
            req["think"] = False
        return req

    def _convert(self, m: dict, names: dict, newest: bool, first: bool) -> list[dict]:
        # newest screen in full; the first message keeps the task (it comes first) but not its old screen
        limit = self.NEW_TEXT_CHARS if newest else (1500 if first else self.OLD_TEXT_CHARS)
        blocks = m.get("content")
        if isinstance(blocks, str):
            return [{"role": m["role"], "content": _cut(blocks, limit)}]
        if m.get("role") == "assistant":
            text, calls = [], []
            for b in blocks or []:
                if b.get("type") == "text":
                    text.append(b.get("text", ""))
                elif b.get("type") == "tool_use":
                    names[b["id"]] = b["name"]
                    calls.append({"function": {"name": b["name"], "arguments": b.get("input") or {}}})
            out = {"role": "assistant", "content": "\n".join(text)}
            if calls:
                out["tool_calls"] = calls
            return [out]
        out: list[dict] = []
        user_text, images = [], []
        for b in blocks or []:
            t = b.get("type")
            if t == "text":
                user_text.append(b.get("text", ""))
            elif t == "image" and newest and not self.no_images:
                images.append(b["source"]["data"])
            elif t == "tool_result":
                txt = []
                c = b.get("content")
                if isinstance(c, str):
                    txt.append(c)
                for cb in c if isinstance(c, list) else []:
                    if cb.get("type") == "text":
                        txt.append(cb.get("text", ""))
                    elif cb.get("type") == "image" and newest and not self.no_images:
                        images.append(cb["source"]["data"])
                prefix = "ERROR: " if b.get("is_error") else ""
                out.append({"role": "tool", "tool_name": names.get(b.get("tool_use_id"), "tool"),
                            "content": prefix + _cut("\n".join(txt), limit)})
        if user_text or (images and not out):
            out.append({"role": "user", "content": _cut("\n".join(user_text), limit)})
        if images:
            out[-1]["images"] = images
        return out

    # ---- Ollama -> Claude shape ----

    def from_ollama(self, r: dict) -> dict:
        msg = r.get("message") or {}
        content = []
        text = (msg.get("content") or "").strip()
        if text:
            content.append({"type": "text", "text": text})
        calls = msg.get("tool_calls") or []
        for c in calls[:1]:  # one desktop action per turn
            f = c.get("function") or {}
            args = f.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            self._ids += 1
            content.append({"type": "tool_use", "id": f"ocall_{self._ids}", "name": f.get("name", ""),
                            "input": args if isinstance(args, dict) else {}})
        if calls:
            stop = "tool_use"
        elif r.get("done_reason") == "length":
            stop = "max_tokens"
        else:
            stop = "end_turn"
        usage = {"input_tokens": int(r.get("prompt_eval_count") or 0),
                 "output_tokens": int(r.get("eval_count") or 0)}
        return {"content": content, "stop_reason": stop, "usage": usage}

    # ---- helpers for Settings ----

    @staticmethod
    def installed_models(url: str) -> list[str]:
        """Names of models already pulled into Ollama (raises on connection errors)."""
        u = (url or OLLAMA_DEFAULT_URL).rstrip("/") + "/api/tags"
        with urllib.request.urlopen(u, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [m.get("name", "") for m in data.get("models", []) if m.get("name")]


def _cut(s: str, n: int) -> str:
    s = s or ""
    return s if len(s) <= n else s[:n] + f"\n…(cut, {len(s) - n} more characters)"


# ------------------------------------------------------------ OpenAI-compatible (NVIDIA, 0.9)

NVIDIA_BASE = "https://integrate.api.nvidia.com/v1"
NVIDIA_DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"


class OpenAICompatClient(LlmClient):
    """Chat Completions (OpenAI shape) behind the Claude-shaped interface. Used for NVIDIA's
    build.nvidia.com endpoints. 0.9 sends it plain questions and web searches only (his option B):
    no screens, no images, no desktop tools."""

    MAX_ATTEMPTS = 3

    def __init__(self, name: str, base_url: Callable[[], str], api_key: Callable[[], str | None],
                 model: Callable[[], str], post: Callable | None = None, timeout: float = 120.0):
        self.name = name
        self._base, self._key, self._model = base_url, api_key, model
        self._post = post or self._http_post
        self._timeout = timeout
        self._cancelled = False
        self._ids = 0

    def cancel(self) -> None:
        self._cancelled = True

    def create_message(self, body: dict) -> dict:
        key = self._key()
        if not key:
            raise ApiError(0, "no_api_key", f"Add your {self.name} API key in Settings first.")
        self._cancelled = False
        req = self.to_openai(body, self._model())
        attempt = 0
        while True:
            if self._cancelled:
                raise Cancelled()
            attempt += 1
            code, text, retry_after = self._post(key, req)
            if self._cancelled:
                raise Cancelled()
            if 200 <= code < 300:
                return self.from_openai(json.loads(text))
            try:
                err = json.loads(text)
                msg = (err.get("error") or {}).get("message") if isinstance(err.get("error"), dict) else \
                    (err.get("detail") or err.get("error") or err.get("message"))
            except (ValueError, AttributeError):
                msg = None
            msg = str(msg or text[:300])
            if (code == 429 or code >= 500) and attempt < self.MAX_ATTEMPTS:
                time.sleep(min(20.0, max(1.0, _to_float(retry_after) or 2.0 * attempt)))
                continue
            raise ApiError(code, f"http_{code}", f"{self.name}: {msg}")

    def _http_post(self, key: str, req: dict):
        url = (self._base() or NVIDIA_BASE).rstrip("/") + "/chat/completions"
        data = json.dumps(req).encode("utf-8")
        r = urllib.request.Request(url, data=data, method="POST", headers={
            "content-type": "application/json", "accept": "application/json", "authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(r, timeout=self._timeout) as resp:
                return resp.status, resp.read().decode("utf-8"), resp.headers.get("retry-after")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace"), e.headers.get("retry-after")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise ApiError(0, "connection_error", f"Could not reach {self.name}: {e}") from e

    # ---- Claude shape -> OpenAI ----

    def to_openai(self, body: dict, model: str) -> dict:
        sys_ = body.get("system")
        if isinstance(sys_, list):
            sys_ = "\n".join(b.get("text", "") for b in sys_)
        msgs: list[dict] = [{"role": "system", "content": sys_ or ""}] if sys_ else []
        for m in body.get("messages", []):
            c = m.get("content")
            if isinstance(c, str):
                msgs.append({"role": m["role"], "content": c})
                continue
            if m.get("role") == "assistant":
                text, calls = [], []
                for b in c or []:
                    if b.get("type") == "text":
                        text.append(b.get("text", ""))
                    elif b.get("type") == "tool_use":
                        calls.append({"id": b["id"], "type": "function", "function": {
                            "name": b["name"], "arguments": json.dumps(b.get("input") or {})}})
                out = {"role": "assistant", "content": "\n".join(text) or None}
                if calls:
                    out["tool_calls"] = calls
                msgs.append(out)
                continue
            texts = []
            for b in c or []:
                t = b.get("type")
                if t == "text":
                    texts.append(b.get("text", ""))
                elif t == "tool_result":
                    rc = b.get("content")
                    if isinstance(rc, list):
                        rc = "\n".join(x.get("text", "") for x in rc if x.get("type") == "text")
                    msgs.append({"role": "tool", "tool_call_id": b.get("tool_use_id", ""),
                                 "content": ("ERROR: " if b.get("is_error") else "") + str(rc or "")})
            if texts:
                msgs.append({"role": "user", "content": "\n".join(texts)})
        req = {"model": model, "messages": msgs, "max_tokens": int(body.get("max_tokens") or 2048),
               "temperature": 0.3, "stream": False}
        tools = [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                   "parameters": _clean_schema(dict(t.get("input_schema") or
                                                                                    {"type": "object", "properties": {}}))}}
                 for t in body.get("tools") or []]
        if tools:
            req["tools"] = tools
            req["tool_choice"] = "auto"
        return req

    # ---- OpenAI -> Claude shape ----

    def from_openai(self, r: dict) -> dict:
        ch = (r.get("choices") or [{}])[0] or {}
        msg = ch.get("message") or {}
        content = []
        text = msg.get("content")
        if isinstance(text, list):
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        text = _strip_think(text or "")
        if text:
            content.append({"type": "text", "text": text})
        for c in msg.get("tool_calls") or []:
            f = c.get("function") or {}
            args = f.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args or "{}")
                except ValueError:
                    args = {}
            self._ids += 1
            content.append({"type": "tool_use", "id": c.get("id") or f"ncall_{self._ids}",
                            "name": f.get("name", ""), "input": args if isinstance(args, dict) else {}})
        uses = any(b["type"] == "tool_use" for b in content)
        fin = ch.get("finish_reason")
        stop = "tool_use" if uses else ("max_tokens" if fin == "length" else "end_turn")
        u = r.get("usage") or {}
        return {"content": content, "stop_reason": stop,
                "usage": {"input_tokens": int(u.get("prompt_tokens") or 0),
                          "output_tokens": int(u.get("completion_tokens") or 0)}}


def _strip_think(t: str) -> str:
    """Reasoning models may put their thinking in <think>…</think> before the answer."""
    import re as _re
    return _re.sub(r"(?s)<think>.*?</think>", "", t).strip()
