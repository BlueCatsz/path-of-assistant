"""Zero-dependency OpenAI-compatible local LLM provider (Ollama, llama.cpp / llama-server, etc.).

Talks directly to the server via ``httpx`` (already a core backend dependency), streams the answer and
runs the model's tool calls in-process (``local_llm_tools``).

Prompt ordering keeps the static system prompt strictly in message[0] so local engines (Ollama,
llama.cpp) and OpenAI-compatible servers can reuse KV-cache prefixes across turns.
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.debug_trace import make_tool_record
from app.local_llm_tools import compact_json, dispatch_local_tool, get_local_llm_tools

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 6
_ANSWER_NOW = (
    "Stop calling tools and do NOT output JSON. "
    "Write a clear, helpful answer for the player using the build context and tool results above."
)
_REACHABILITY_CACHE_TTL_S = 10.0
_reachability_cache: dict[str, tuple[float, bool]] = {}


# A mistyped address is an error of its own in httpx, not an HTTPError
_NO_CONTACT = (httpx.HTTPError, httpx.InvalidURL, OSError)


def normalize_base_url(base_url: str) -> str:
    """Normalize an Ollama or OpenAI-compatible server URL to end with ``/v1``."""
    raw = (base_url or "http://127.0.0.1:11434/v1").strip().rstrip("/")
    if not raw:
        raw = "http://127.0.0.1:11434/v1"
    # Users often paste a full endpoint from docs; reduce it back to the server base.
    for suffix in ("/chat/completions", "/completions", "/models", "/api/chat", "/api/generate", "/api/tags"):
        if raw.lower().endswith(suffix):
            raw = raw[: -len(suffix)].rstrip("/")
            break
    if raw.endswith("/v1"):
        return raw
    if raw.endswith("/api"):
        return raw[:-4] + "/v1"
    return raw + "/v1"


def is_ollama_url(base_url: str) -> bool:
    """Heuristic check for native Ollama servers (port 11434 or ``/api`` path)."""
    raw = (base_url or "").strip().lower().rstrip("/")
    return ":11434" in raw or raw.endswith("/api")


def _root_url(base_url: str) -> str:
    v1 = normalize_base_url(base_url)
    return v1[:-3] if v1.endswith("/v1") else v1


def _auth_headers(api_key: str = "") -> dict[str, str]:
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    return headers


def _parse_models_payload(data: Any) -> list[dict[str, str]]:
    """Parse OpenAI ``/v1/models`` or Ollama ``/api/tags`` responses into ``[{id, label}]``."""
    seen: dict[str, str] = {}
    if isinstance(data, dict):
        items = data.get("data") or data.get("models") or []
        if isinstance(items, list):
            for entry in items:
                if not isinstance(entry, dict):
                    continue
                model_id = str(entry.get("id") or entry.get("name") or "").strip()
                if model_id and model_id not in seen:
                    label = str(entry.get("label") or entry.get("name") or model_id).strip()
                    seen[model_id] = label
    return [{"id": k, "label": v} for k, v in seen.items()]


def list_local_llm_models(
    base_url: str,
    api_key: str = "",
    timeout: float = 5.0,
) -> list[dict[str, str]]:
    """Query ``/v1/models`` with fallback to Ollama's ``/api/tags``."""
    v1 = normalize_base_url(base_url)
    root = _root_url(base_url)
    headers = _auth_headers(api_key)
    try:
        with httpx.Client(timeout=timeout, headers=headers) as client:
            for url in (f"{v1}/models", f"{root}/api/tags"):
                try:
                    resp = client.get(url)
                    if resp.status_code == 200:
                        models = _parse_models_payload(resp.json())
                        if models:
                            return models
                except (httpx.HTTPError, ValueError):
                    continue
    except Exception as exc:  # noqa: BLE001 - local server may be stopped
        logger.debug("Local LLM model listing failed for %s: %s", base_url, exc)
    return []


def is_local_llm_reachable(base_url: str, timeout: float = 1.5, use_cache: bool = True) -> bool:
    """Fast check whether the local OpenAI-compatible server is responding."""
    v1 = normalize_base_url(base_url)
    now = time.monotonic()
    if use_cache:
        cached = _reachability_cache.get(v1)
        if cached and now - cached[0] < _REACHABILITY_CACHE_TTL_S:
            return cached[1]
    root = _root_url(base_url)
    ok = False
    try:
        with httpx.Client(timeout=timeout) as client:
            for url in (f"{v1}/models", f"{root}/api/tags"):
                try:
                    resp = client.get(url)
                    if resp.status_code < 500:
                        ok = True
                        break
                except httpx.HTTPError:
                    continue
    except Exception:  # noqa: BLE001
        ok = False
    if use_cache:
        _reachability_cache[v1] = (now, ok)
    return ok


def _safe_int(value: Any) -> int:
    try:
        return max(0, int(float(value or 0)))
    except (TypeError, ValueError, OverflowError):
        return 0


def get_local_llm_status(
    base_url: str,
    api_key: str = "",
    timeout: float = 2.0,
) -> dict[str, Any]:
    """Query Ollama's native ``/api/ps`` to report which local models are currently loaded in VRAM."""
    root = _root_url(base_url)
    headers = _auth_headers(api_key)
    empty: dict[str, Any] = {
        "reachable": False,
        "loaded_count": 0,
        "vram_bytes": 0,
        "vram_gb": 0.0,
        "loaded_models": [],
    }
    try:
        with httpx.Client(timeout=timeout, headers=headers) as client:
            resp = client.get(f"{root}/api/ps")
            if resp.status_code != 200:
                return empty
            data = resp.json()
    except (*_NO_CONTACT, ValueError):
        return empty
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        return {**empty, "reachable": True}
    loaded: list[dict[str, Any]] = []
    total_vram = 0
    for item in models:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("model") or "").strip()
        if not name:
            continue
        vram_bytes = _safe_int(item.get("size_vram"))
        size_bytes = _safe_int(item.get("size"))
        total_vram += vram_bytes
        loaded.append(
            {
                "name": name,
                "size_bytes": size_bytes,
                "size_vram_bytes": vram_bytes,
                "vram_gb": round(vram_bytes / (1024**3), 2),
                "expires_at": str(item.get("expires_at") or ""),
            }
        )
    return {
        "reachable": True,
        "loaded_count": len(loaded),
        "vram_bytes": total_vram,
        "vram_gb": round(total_vram / (1024**3), 2),
        "loaded_models": loaded,
    }


def unload_local_llm_models(
    base_url: str,
    model: str | None = None,
    api_key: str = "",
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Ask Ollama to unload ``model`` (or every currently loaded model) from GPU VRAM immediately."""
    root = _root_url(base_url)
    headers = _auth_headers(api_key)
    targets = [model.strip()] if model and model.strip() else [
        m["name"] for m in get_local_llm_status(base_url, api_key=api_key, timeout=2.0)["loaded_models"]
    ]
    unloaded: list[str] = []
    errors: list[str] = []
    if targets:
        try:
            with httpx.Client(timeout=timeout, headers=headers) as client:
                for name in targets:
                    try:
                        resp = client.post(
                            f"{root}/api/generate",
                            json={"model": name, "keep_alive": 0},
                        )
                        if resp.status_code == 200:
                            unloaded.append(name)
                        else:
                            errors.append(f"{name}: HTTP {resp.status_code}")
                    except (httpx.HTTPError, httpx.InvalidURL) as exc:
                        errors.append(f"{name}: {exc}")
        except OSError as exc:
            errors.append(str(exc))
    status = get_local_llm_status(base_url, api_key=api_key, timeout=2.0)
    return {"unloaded": unloaded, "errors": errors, "status": status}


def _tool_call_index(tc: dict[str, Any], acc: dict[int, dict[str, Any]]) -> int:
    """Slot for one streamed tool-call delta.

    OpenAI streams fragments of each call under a stable integer ``index``. Some compatible servers
    send ``"index": null`` (which used to crash the turn) or omit it and send each call whole: a delta
    that carries a new ``id`` or a fresh function name then starts its own slot instead of being glued
    onto the previous call (``poe2_tree_searchpoe2_wiki_search``). A delta that repeats the previous
    call's name only starts a new slot once that call's arguments are complete JSON, because some
    servers repeat the name on every fragment of one call.
    """
    raw = tc.get("index")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    if not acc:
        return 0
    last = max(acc)
    prev = acc[last]
    fn = tc.get("function") or {}
    tc_id, prev_id = tc.get("id"), prev.get("id")
    if tc_id and prev_id:
        return last + 1 if tc_id != prev_id else last
    name, prev_name = fn.get("name"), prev["function"].get("name")
    if not (name and prev_name):
        return last
    if name != prev_name:
        return last + 1
    return last + 1 if _is_complete_json(prev["function"].get("arguments") or "") else last


def _is_complete_json(text: str) -> bool:
    if not text.strip():
        return False
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


def _is_tools_unsupported_error(status_code: int, body: str) -> bool:
    if status_code not in (400, 422):
        return False
    lower = (body or "").lower()
    return "tool" in lower and ("not support" in lower or "unsupported" in lower or "does not support" in lower)


def _json_values(text: str) -> list[Any]:
    """The JSON values in ``text``: one value, a list of them, or one per line. Empty when any part is not JSON."""
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, list) else [parsed]
    except ValueError:
        pass
    try:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    except ValueError:
        return []


def _text_tool_call(item: Any, allowed_names: set[str]) -> tuple[str, dict[str, Any]] | None:
    """(name, arguments) when ``item`` is a call of an offered tool.

    Some models wrap the call as ``{"function": {...}}`` or write "parameters" instead of
    "arguments", and many send the arguments as a JSON string.
    """
    if isinstance(item, dict) and isinstance(item.get("function"), dict) and "name" not in item:
        item = item["function"]
    if not isinstance(item, dict):
        return None
    name, args = item.get("name"), item.get("arguments", item.get("parameters", {}))
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except ValueError:
            return None
    if not isinstance(name, str) or name not in allowed_names or not isinstance(args, dict):
        return None
    return name, args


def _extract_text_tool_calls(text: str, allowed_names: set[str]) -> list[dict[str, Any]]:
    """Tool calls some models (e.g. qwen2.5-coder) write as plain JSON text. Empty unless the whole text is calls."""
    stripped = (text or "").strip()
    lines = stripped.splitlines()
    if stripped.startswith("```") and len(lines) >= 3 and lines[-1].strip() == "```":
        stripped = "\n".join(lines[1:-1]).strip()
    if not allowed_names or not stripped.startswith(("{", "[")):
        return []
    calls = [_text_tool_call(item, allowed_names) for item in _json_values(stripped)]
    if None in calls:
        return []
    return [
        {
            "id": f"text_call_{number}",
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
        }
        for number, (name, args) in enumerate(calls)
    ]


def _could_be_text_tool_call(text: str) -> bool:
    """True while buffered streaming text might still turn out to be a JSON/fenced tool call."""
    s = text.lstrip()
    if not s:
        return True
    if s.startswith("{") or s.startswith("["):
        return True
    # Only a code fence can wrap a tool call; a reply that opens with inline `code` must stream normally.
    return s.startswith("```") or (len(s) < 3 and "```".startswith(s))


def _json_object(raw: Any) -> dict[str, Any]:
    """A JSON object that may arrive decoded, as text, or as garbage (then empty)."""
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def _objects(raw: Any) -> list[dict[str, Any]]:
    """The objects of a list that may be garbage (then empty)."""
    return [entry for entry in raw if isinstance(entry, dict)] if isinstance(raw, list) else []


def _text(raw: Any) -> str:
    """Streamed text. Tool arguments may also come as a finished object."""
    return raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False) if raw and isinstance(raw, dict) else ""


class _ServerError(Exception):
    """The server refused the request, or stopped the answer with an error."""

    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"Local LLM error ({status}): {body[:300]}")
        self.no_tool_support = _is_tools_unsupported_error(status, body)


Calls = dict[int, dict[str, Any]]
Usage = dict[str, int]


class _OpenAiApi:
    """``/chat/completions``: llama.cpp and every other OpenAI-compatible server."""

    def __init__(self, base_url: str, model: str) -> None:
        self.endpoint = f"{normalize_base_url(base_url)}/chat/completions"
        self._request: dict[str, Any] = {"model": model, "stream": True, "stream_options": {"include_usage": True}}

    def payload(self, conversation: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        return {**self._request, "messages": conversation, **({"tools": tools} if tools else {})}

    def read_line(self, line: str, calls: Calls, usage: Usage) -> str:
        """The text in one streamed line; its tool calls and token counts go into ``calls`` and ``usage``."""
        if not line.startswith("data:"):
            return ""
        chunk = _json_object(line[5:])
        counts = chunk.get("usage")
        if isinstance(counts, dict):
            usage["input_tokens"] += _safe_int(counts.get("prompt_tokens"))
            usage["output_tokens"] += _safe_int(counts.get("completion_tokens"))
            details = counts.get("prompt_tokens_details")
            if isinstance(details, dict):
                usage["cache_read_tokens"] += _safe_int(details.get("cached_tokens"))
        choices = _objects(chunk.get("choices"))
        delta = _json_object(choices[0].get("delta")) if choices else {}
        for part in _objects(delta.get("tool_calls")):
            self._add_call_part(part, calls)
        return _text(delta.get("content"))

    @staticmethod
    def _add_call_part(part: dict[str, Any], calls: Calls) -> None:
        call = calls.setdefault(
            _tool_call_index(part, calls), {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}
        )
        call["id"] = part.get("id") or call["id"]
        given, function = _json_object(part.get("function")), call["function"]
        name = _text(given.get("name"))
        # Some servers repeat the full name on every fragment: don't double it.
        if function["name"] != name:
            function["name"] += name
        function["arguments"] += _text(given.get("arguments"))

    def call_message(self, text: str, calls: list[dict[str, Any]]) -> dict[str, Any]:
        return {"role": "assistant", "content": text or None, "tool_calls": calls}

    def result_message(self, call: dict[str, Any], result: str) -> dict[str, Any]:
        return {"role": "tool", "tool_call_id": call["id"] or call["function"]["name"], "content": result}


class _OllamaApi(_OpenAiApi):
    """Ollama's own ``/api/chat``: the only way to set the context size."""

    def __init__(self, base_url: str, model: str, num_ctx: int) -> None:
        self.endpoint = f"{_root_url(base_url)}/api/chat"
        self._request = {"model": model, "stream": True, "options": {"num_ctx": int(num_ctx)}}

    def read_line(self, line: str, calls: Calls, usage: Usage) -> str:
        chunk = _json_object(line)
        if chunk.get("error"):
            raise _ServerError(500, str(chunk["error"]))
        if chunk.get("done"):
            usage["input_tokens"] += _safe_int(chunk.get("prompt_eval_count"))
            usage["output_tokens"] += _safe_int(chunk.get("eval_count"))
        message = _json_object(chunk.get("message"))
        for part in _objects(message.get("tool_calls")):
            function = _json_object(part.get("function"))
            args = function.get("arguments", {})
            # Ollama sends complete calls, possibly spread over several chunks: always append, or a
            # later chunk overwrites an earlier call.
            number = len(calls)
            calls[number] = {
                "id": part.get("id") or f"ollama_call_{number}",
                "type": "function",
                "function": {
                    "name": str(function.get("name") or ""),
                    "arguments": args if isinstance(args, str) else json.dumps(args, ensure_ascii=False),
                },
            }
        return _text(message.get("content"))

    def call_message(self, text: str, calls: list[dict[str, Any]]) -> dict[str, Any]:
        # The calls go back with their arguments as objects, so the model's chat template shows what
        # it already ran; without them it tends to repeat calls.
        made = [
            {"function": {"name": c["function"]["name"], "arguments": _json_object(c["function"]["arguments"])}} for c in calls
        ]
        return {"role": "assistant", "content": text, "tool_calls": made}

    def result_message(self, call: dict[str, Any], result: str) -> dict[str, Any]:
        return {"role": "tool", "tool_name": call["function"]["name"], "content": result}


class _TextGate:
    """Holds text back while it could still be a tool call written as JSON, so the player never sees raw JSON."""

    def __init__(self, holding: bool) -> None:
        self._holding = holding
        self._held = ""

    def pass_on(self, text: str) -> str:
        """The text that may be shown now."""
        self._held += text
        if self._holding and _could_be_text_tool_call(self._held):
            return ""
        self._holding = False
        return self.release()

    def release(self) -> str:
        held, self._held = self._held, ""
        return held


@dataclass
class _Reply:
    """What the model said in one round: text, or the tool calls it asked for (then text can come with them)."""

    text: str = ""
    calls: list[dict[str, Any]] = field(default_factory=list)


async def _stream_reply(
    client: httpx.AsyncClient,
    api: _OpenAiApi,
    conversation: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    usage: Usage,
    reply: _Reply,
) -> AsyncGenerator[str, None]:
    """Ask once and fill ``reply``. Yields the text the player may see already (see ``_TextGate``)."""
    gate = _TextGate(holding=bool(tools))
    streamed_calls: Calls = {}
    async with client.stream("POST", api.endpoint, json=api.payload(conversation, tools)) as resp:
        if resp.status_code >= 400:
            raise _ServerError(resp.status_code, (await resp.aread()).decode("utf-8", errors="replace"))
        async for line in resp.aiter_lines():
            if line.strip() == "data: [DONE]":
                break
            part = api.read_line(line, streamed_calls, usage)
            reply.text += part
            if part and (visible := gate.pass_on(part)):
                yield visible
    if tools and streamed_calls:
        reply.calls = [streamed_calls[number] for number in sorted(streamed_calls)]
    elif tools:
        reply.calls = _extract_text_tool_calls(reply.text, {t["function"]["name"] for t in tools})
        if reply.calls:
            reply.text = ""  # it was the call itself, not something said to the player
    if not reply.calls and (rest := gate.release()):
        yield rest


async def _run_calls(
    calls: list[dict[str, Any]],
    api: _OpenAiApi,
    conversation: list[dict[str, Any]],
    seen: set[str],
    records: list[dict[str, Any]],
) -> AsyncGenerator[dict[str, Any], None]:
    """Run the calls the model asked for and add their results to the conversation, one status event per call run."""
    for call in calls:
        name, args = call["function"]["name"], _json_object(call["function"]["arguments"])
        signature = f"{name} {json.dumps(args, sort_keys=True, ensure_ascii=False)}"
        if signature in seen:
            result: Any = {
                "error": "duplicate_call",
                "message": "Already called with these exact arguments. Do NOT repeat it; answer the player now.",
            }
        else:
            seen.add(signature)
            yield {"type": "status", "tool": name, "label": f"Running {name}..."}
            result = await dispatch_local_tool(name, args)
            records.append(make_tool_record(name, args, result))
        conversation.append(api.result_message(call, compact_json(result)))


async def run_ollama_turn(
    base_url: str,
    *,
    model: str,
    prompt: str = "",
    messages: list[dict[str, Any]] | None = None,
    api_key: str = "",
    timeout_seconds: int = 180,
    use_tools: bool = True,
    num_ctx: int = 32768,
    use_native_ollama: bool = False,
) -> AsyncGenerator[dict[str, Any], None]:
    """Stream one turn from Ollama (native ``/api/chat`` with ``num_ctx``) or an OpenAI-compatible server."""
    api = _OllamaApi(base_url, model, num_ctx) if use_native_ollama else _OpenAiApi(base_url, model)
    conversation: list[dict[str, Any]] = list(messages) if messages else [{"role": "user", "content": prompt}]
    tools = get_local_llm_tools() if use_tools else []
    shown: list[str] = []
    records: list[dict[str, Any]] = []
    seen_calls: set[str] = set()
    usage: Usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0}

    def token(text: str) -> dict[str, Any]:
        shown.append(text)
        return {"type": "token", "text": text}

    def failed(message: str) -> dict[str, Any]:
        return {"type": "_turn_error", "message": message, "streamed_any_delta": bool(shown), "tool_calls": records}

    if not model:
        yield failed("No local model configured. Set OLLAMA_AUTO_MODEL or pick a model in Settings.")
        return

    timeout = httpx.Timeout(timeout_seconds, connect=10.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, headers=_auth_headers(api_key)) as client:
            for round_number in range(MAX_TOOL_ROUNDS + 1):
                reply = _Reply()
                try:
                    async with contextlib.aclosing(_stream_reply(client, api, conversation, tools, usage, reply)) as texts:
                        async for text in texts:
                            yield token(text)
                except _ServerError as exc:
                    if not (tools and exc.no_tool_support):
                        yield failed(str(exc))
                        return
                    tools = []
                    yield {
                        "type": "status",
                        "tool": "ollama",
                        "label": f"{model} does not support native tools — answering with precomputed context...",
                    }
                    continue
                if not reply.calls:
                    break

                conversation.append(api.call_message(reply.text, reply.calls))
                calls_before = len(seen_calls)
                async for event in _run_calls(reply.calls, api, conversation, seen_calls, records):
                    yield event
                # Stop a model that repeats itself or never finishes, and make it answer in plain words.
                if len(seen_calls) == calls_before or round_number == MAX_TOOL_ROUNDS - 1:
                    tools = []
                    conversation.append({"role": "user", "content": _ANSWER_NOW})
    except _NO_CONTACT as exc:
        yield failed(f"Could not reach local LLM at {normalize_base_url(base_url)}: {exc}")
        return

    yield {
        "type": "_turn_result",
        "conversation_id": "",
        "response": "".join(shown),
        "usage": usage,
        "streamed_any_delta": bool(shown),
        "tool_calls": records,
    }
