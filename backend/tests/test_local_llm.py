"""Tests for the OpenAI-compatible local LLM provider (Ollama / llama.cpp)."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import agent, app_settings, cli_models, local_llm, local_llm_tools, passive_respec
from app.config import Settings
from app.tools import trade_price


class _FakeStreamResponse:
    def __init__(self, status_code: int, lines: list[str] | None = None, body: str = "") -> None:
        self.status_code = status_code
        self._lines = lines or []
        self._body = body.encode("utf-8")

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def aread(self) -> bytes:
        return self._body

    async def aiter_lines(self):
        for line in self._lines:
            yield line


class _FakeAsyncClient:
    def __init__(self, responses: list[_FakeStreamResponse], recorded_payloads: list[dict], **_kw) -> None:
        self._responses = responses
        self._recorded = recorded_payloads

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    def stream(self, _method: str, _url: str, json: dict):
        self._recorded.append(json)
        return self._responses.pop(0)


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}"


def test_normalize_base_url_handles_ollama_and_llama_cpp():
    assert local_llm.normalize_base_url("http://127.0.0.1:11434") == "http://127.0.0.1:11434/v1"
    assert local_llm.normalize_base_url("http://127.0.0.1:11434/") == "http://127.0.0.1:11434/v1"
    assert local_llm.normalize_base_url("http://127.0.0.1:11434/v1/") == "http://127.0.0.1:11434/v1"
    assert local_llm.normalize_base_url("http://127.0.0.1:11434/api") == "http://127.0.0.1:11434/v1"
    assert local_llm.normalize_base_url("http://127.0.0.1:8080/v1") == "http://127.0.0.1:8080/v1"


def test_stream_tokens_and_usage(monkeypatch):
    recorded: list[dict] = []
    responses = [
        _FakeStreamResponse(
            200,
            [
                _sse({"choices": [{"delta": {"content": "Cap your "}}]}),
                _sse({"choices": [{"delta": {"content": "elemental res."}}]}),
                _sse({
                    "choices": [],
                    "usage": {
                        "prompt_tokens": 120,
                        "completion_tokens": 18,
                        "prompt_tokens_details": {"cached_tokens": 64},
                    },
                }),
                "data: [DONE]",
            ],
        )
    ]
    monkeypatch.setattr(local_llm.httpx, "AsyncClient", lambda **kw: _FakeAsyncClient(responses, recorded, **kw))

    async def _run():
        return [
            ev
            async for ev in local_llm.run_ollama_turn(
                "http://127.0.0.1:11434/v1",
                model="qwen2.5-coder:7b",
                messages=[{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
            )
        ]

    events = asyncio.run(_run())
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Cap your elemental res."
    result = [e for e in events if e["type"] == "_turn_result"][0]
    assert result["response"] == "Cap your elemental res."
    assert result["usage"] == {"input_tokens": 120, "output_tokens": 18, "cache_read_tokens": 64}
    assert result["streamed_any_delta"] is True
    assert recorded[0]["model"] == "qwen2.5-coder:7b"
    assert recorded[0]["messages"][0]["role"] == "system"


def test_native_tool_call_loop_executes_tree_search_and_pob_section(monkeypatch):
    recorded: list[dict] = []
    responses = [
        _FakeStreamResponse(
            200,
            [
                _sse({
                    "choices": [{
                        "delta": {
                            "tool_calls": [{
                                "index": 0,
                                "id": "call_1",
                                "function": {"name": "poe2_tree_search", "arguments": '{"query": "Acrob'},
                            }]
                        }
                    }]
                }),
                _sse({
                    "choices": [{
                        "delta": {
                            "tool_calls": [{
                                "index": 0,
                                "function": {"arguments": 'atics", "node_type": "keystone"}'},
                            }]
                        }
                    }]
                }),
                _sse({
                    "choices": [{
                        "delta": {
                            "tool_calls": [{
                                "index": 1,
                                "id": "call_2",
                                "function": {"name": "poe2_pob_build_section", "arguments": '{"build_id": "bad"}'},
                            }]
                        }
                    }]
                }),
                "data: [DONE]",
            ],
        ),
        _FakeStreamResponse(
            200,
            [
                _sse({"choices": [{"delta": {"content": "Found Acrobatics."}}]}),
                "data: [DONE]",
            ],
        ),
    ]
    monkeypatch.setattr(local_llm.httpx, "AsyncClient", lambda **kw: _FakeAsyncClient(responses, recorded, **kw))

    async def _run():
        return [
            ev
            async for ev in local_llm.run_ollama_turn(
                "http://127.0.0.1:11434/v1",
                model="qwen2.5-coder:14b",
                messages=[{"role": "user", "content": "Find Acrobatics"}],
            )
        ]

    events = asyncio.run(_run())
    statuses = [e["tool"] for e in events if e["type"] == "status"]
    assert statuses == ["poe2_tree_search", "poe2_pob_build_section"]
    assert any(e["type"] == "_turn_result" and e["response"] == "Found Acrobatics." for e in events)
    # Second round includes compact tool responses
    tool_msgs = [m for m in recorded[1]["messages"] if m["role"] == "tool"]
    assert len(tool_msgs) == 2
    assert "Acrobatics" in tool_msgs[0]["content"]
    assert "error" in tool_msgs[1]["content"]


def test_http_400_tools_unsupported_retries_without_tools(monkeypatch):
    recorded: list[dict] = []
    responses = [
        _FakeStreamResponse(400, body='{"error":"registry.ollama.ai/mistral:latest does not support tools"}'),
        _FakeStreamResponse(
            200,
            [_sse({"choices": [{"delta": {"content": "Fallback answer"}}]}), "data: [DONE]"],
        ),
    ]
    monkeypatch.setattr(local_llm.httpx, "AsyncClient", lambda **kw: _FakeAsyncClient(responses, recorded, **kw))

    async def _run():
        return [
            ev
            async for ev in local_llm.run_ollama_turn(
                "http://127.0.0.1:11434/v1",
                model="mistral:latest",
                messages=[{"role": "user", "content": "hi"}],
            )
        ]

    events = asyncio.run(_run())
    assert "tools" in recorded[0]
    assert "tools" not in recorded[1]
    assert any(e["type"] == "status" and "does not support native tools" in e["label"] for e in events)
    assert any(e["type"] == "_turn_result" and e["response"] == "Fallback answer" for e in events)


def test_connection_error_triggers_cli_fallback(monkeypatch):
    class _FailingClient:
        def __init__(self, **_kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

        def stream(self, *_a, **_kw):
            raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(local_llm.httpx, "AsyncClient", _FailingClient)
    settings = Settings(_env_file=None, cli_provider="ollama", cli_fallback_provider="claude")

    async def fake_run_cli_turn(**kwargs):
        if kwargs["provider"] == "ollama":
            async for ev in local_llm.run_ollama_turn(
                kwargs["bin_path"], model=kwargs["model"], messages=kwargs.get("messages"), prompt=kwargs["prompt"]
            ):
                yield ev
        else:
            yield {"type": "token", "text": "Handled by claude"}
            yield {"type": "_turn_result", "conversation_id": "c-1", "response": "Handled by claude", "streamed_any_delta": True}

    async def _run():
        out = []
        with (
            patch("app.agent.get_settings", return_value=settings),
            patch("app.agent.shutil.which", side_effect=lambda b: f"/bin/{b}"),
            patch("app.agent._run_cli_turn", side_effect=fake_run_cli_turn),
        ):
            async for ev in agent.stream_poe2_chat(history=[{"role": "user", "content": "Hello"}]):
                out.append(ev)
        return out

    events = asyncio.run(_run())
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Handled by claude"
    assert any(e["type"] == "status" and "answering with claude" in e["label"] for e in events)
    assert events[-1]["type"] == "done"


def test_list_local_llm_models_supports_openai_and_ollama_tags(monkeypatch):
    class _FakeResp:
        def __init__(self, code: int, data: dict) -> None:
            self.status_code = code
            self._data = data

        def json(self) -> dict:
            return self._data

    def make_client(mapping: dict[str, _FakeResp]):
        class _Client:
            def __init__(self, **_kw):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def get(self, url: str):
                return mapping[url]

        return _Client

    # /v1/models (llama-server / Ollama OpenAI compat)
    monkeypatch.setattr(
        local_llm.httpx,
        "Client",
        make_client({"http://127.0.0.1:8080/v1/models": _FakeResp(200, {"data": [{"id": "qwen3-14b.gguf"}]})}),
    )
    assert local_llm.list_local_llm_models("http://127.0.0.1:8080/v1") == [
        {"id": "qwen3-14b.gguf", "label": "qwen3-14b.gguf"}
    ]

    # Fallback to Ollama /api/tags
    monkeypatch.setattr(
        local_llm.httpx,
        "Client",
        make_client({
            "http://127.0.0.1:11434/v1/models": _FakeResp(404, {}),
            "http://127.0.0.1:11434/api/tags": _FakeResp(200, {"models": [{"name": "qwen2.5-coder:7b"}]}),
        }),
    )
    assert local_llm.list_local_llm_models("http://127.0.0.1:11434") == [
        {"id": "qwen2.5-coder:7b", "label": "qwen2.5-coder:7b"}
    ]

    # cli_models caches ollama results
    monkeypatch.setattr(cli_models, "_cache", {})
    monkeypatch.setattr(
        cli_models, "get_settings", lambda: Settings(_env_file=None, ollama_base_url="http://127.0.0.1:11434")
    )
    assert cli_models.list_cli_models("ollama") == [{"id": "qwen2.5-coder:7b", "label": "qwen2.5-coder:7b"}]


def test_app_settings_allows_ollama_when_reachable_without_binary(monkeypatch, tmp_path):
    monkeypatch.delenv(trade_price.ENABLE_ENV, raising=False)
    monkeypatch.setattr(trade_price, "ENV_FILE", tmp_path / "no.env")
    monkeypatch.setattr(trade_price, "SETTINGS_FILE", tmp_path / "data" / "app_settings.json")
    cli = Settings(_env_file=None, cli_provider="agy", ollama_base_url="http://127.0.0.1:8080/v1")
    monkeypatch.setattr(app_settings, "get_settings", lambda: cli)
    monkeypatch.setattr(app_settings.shutil, "which", lambda name: None if name == "ollama" else name)
    monkeypatch.setattr(app_settings, "is_local_llm_reachable", lambda url: url == "http://127.0.0.1:8080/v1")

    app = FastAPI()
    app.include_router(app_settings.router)
    client = TestClient(app)

    res = client.put("/api/settings", json={"cli_provider": "ollama"})
    assert res.status_code == 200
    assert res.json()["cli"]["provider"] == "ollama"
    assert any(o["id"] == "ollama" and o["installed"] is True for o in res.json()["cli"]["options"])


def test_trade_price_stays_disabled_by_default_in_local_tools(monkeypatch, tmp_path):
    monkeypatch.delenv(trade_price.ENABLE_ENV, raising=False)
    monkeypatch.setattr(trade_price, "ENV_FILE", tmp_path / "no.env")
    monkeypatch.setattr(trade_price, "SETTINGS_FILE", tmp_path / "no_settings.json")

    names = [t["function"]["name"] for t in local_llm.get_local_llm_tools()]
    assert "poe2_trade_search_link" in names
    assert "poe2_trade_price" not in names

    res = asyncio.run(local_llm.dispatch_local_tool("poe2_trade_price", {"category": "ring"}))
    assert res["error"] == "price_check_disabled"


def test_ollama_messages_preserve_kv_cache_prefix_order():
    msgs = agent._build_ollama_messages(
        [
            {"role": "user", "content": "First Q"},
            {"role": "assistant", "content": "First A"},
            {"role": "user", "content": "Second Q"},
        ],
        sources_mode="wiki_only",
        character_memory={"class_name": "Ranger"},
        loaded_build={"title": "Test Build", "pob_stats": {"defence": {"life": 1200}}},
        precomputed_blocks=["### Deterministic PoE 2 Item Parser Output\nDPS: 400"],
    )
    assert msgs[0]["role"] == "system"
    assert "poe2_tree_search" in msgs[0]["content"]
    assert msgs[1]["role"] == "system"
    assert "Test Build" in msgs[1]["content"]
    assert [m["role"] for m in msgs[2:]] == ["user", "assistant", "user"]
    assert "PRECOMPUTED DETERMINISTIC DATA" in msgs[-1]["content"]
    assert "Second Q" in msgs[-1]["content"]


def test_default_provider_remains_agy():
    assert Settings(_env_file=None).cli_provider == "agy"


def test_extract_text_tool_calls_handles_ollama_qwen_formats():
    allowed = {"poe2_tree_search", "poe2_wiki_search"}
    single = '{"name": "poe2_tree_search", "arguments": {"query": "Acrobatics"}}'
    assert [c["function"]["name"] for c in local_llm._extract_text_tool_calls(single, allowed)] == ["poe2_tree_search"]

    fenced_multi = (
        "```json\n"
        '{"name": "poe2_tree_search", "arguments": {"query": "Acrobatics"}}\n'
        '{"name": "poe2_wiki_search", "arguments": {"query": "Spirit"}}\n'
        "```"
    )
    calls = local_llm._extract_text_tool_calls(fenced_multi, allowed)
    assert [c["function"]["name"] for c in calls] == ["poe2_tree_search", "poe2_wiki_search"]

    # Reject unknown tool names or normal prose
    assert local_llm._extract_text_tool_calls('{"name": "rm_rf", "arguments": {}}', allowed) == []
    assert local_llm._extract_text_tool_calls("Normal answer about PoE 2.", allowed) == []


def test_native_ollama_sends_num_ctx_buffers_json_and_blocks_duplicate_loops(monkeypatch):
    recorded: list[dict] = []
    responses = [
        # Round 1: plain-text fenced JSON tool call -> must NOT stream raw JSON to UI
        _FakeStreamResponse(
            200,
            [
                json.dumps({"message": {"content": "```json\n{\"name\": \"poe2_tree_search\","}, "done": False}),
                json.dumps({"message": {"content": " \"arguments\": {\"query\": \"Acrobatics\"}}\n```"}, "done": False}),
                json.dumps({"done": True, "prompt_eval_count": 8500, "eval_count": 24}),
            ],
        ),
        # Round 2: tries the exact same tool call again -> duplicate circuit-breaker stops loop
        _FakeStreamResponse(
            200,
            [
                json.dumps({"message": {"content": "{\"name\": \"poe2_tree_search\", \"arguments\": {\"query\": \"Acrobatics\"}}"}, "done": False}),
                json.dumps({"done": True, "prompt_eval_count": 8700, "eval_count": 20}),
            ],
        ),
        # Round 3: tools disabled with plain-English nudge -> clean answer streams through
        _FakeStreamResponse(
            200,
            [
                json.dumps({"message": {"content": "Cap your Fire Resistance first."}, "done": False}),
                json.dumps({"done": True, "prompt_eval_count": 8900, "eval_count": 12}),
            ],
        ),
    ]
    monkeypatch.setattr(local_llm.httpx, "AsyncClient", lambda **kw: _FakeAsyncClient(responses, recorded, **kw))

    async def _run():
        return [
            ev
            async for ev in local_llm.run_ollama_turn(
                "http://127.0.0.1:11434/v1",
                model="qwen2.5-coder:14b",
                messages=[{"role": "system", "content": "sys"}, {"role": "user", "content": "Check build"}],
                num_ctx=32768,
                use_native_ollama=True,
            )
        ]

    events = asyncio.run(_run())
    # num_ctx passed on every Ollama native /api/chat request
    assert all(p.get("options", {}).get("num_ctx") == 32768 for p in recorded)
    # Tool executed only ONCE (duplicate blocked)
    assert [e["tool"] for e in events if e["type"] == "status"] == ["poe2_tree_search"]
    # Round 3 has tools stripped so model MUST answer cleanly
    assert "tools" not in recorded[2]
    # ZERO raw JSON leaked into user-visible tokens
    final_text = "".join(e["text"] for e in events if e["type"] == "token")
    assert final_text == "Cap your Fire Resistance first."
    assert '{"name"' not in final_text

def test_normalize_base_url_strips_pasted_endpoints():
    assert local_llm.normalize_base_url("http://127.0.0.1:11434/v1/chat/completions") == "http://127.0.0.1:11434/v1"
    assert local_llm.normalize_base_url("http://127.0.0.1:11434/api/chat") == "http://127.0.0.1:11434/v1"
    assert local_llm.normalize_base_url("http://localhost:8080/v1/models/") == "http://localhost:8080/v1"


def test_streamed_tool_calls_without_index_are_not_glued_or_crash(monkeypatch):
    recorded: list[dict] = []
    responses = [
        _FakeStreamResponse(
            200,
            [
                _sse({"choices": [{"delta": {"tool_calls": [{"index": None, "id": "a", "function": {"name": "poe2_tree_search", "arguments": "{\"query\": \"A\"}"}}]}}]}),
                _sse({"choices": [{"delta": {"tool_calls": [{"id": "b", "function": {"name": "poe2_wiki_search", "arguments": "{\"query\": \"B\"}"}}]}}]}),
                "data: [DONE]",
            ],
        ),
        _FakeStreamResponse(200, [_sse({"choices": [{"delta": {"content": "Done."}}]}), "data: [DONE]"]),
    ]
    monkeypatch.setattr(local_llm.httpx, "AsyncClient", lambda **kw: _FakeAsyncClient(responses, recorded, **kw))
    called: list[str] = []

    async def fake_dispatch(name, args):
        called.append(f"{name}:{args.get('query')}")
        return {"ok": True}

    monkeypatch.setattr(local_llm, "dispatch_local_tool", fake_dispatch)

    async def _run():
        return [ev async for ev in local_llm.run_ollama_turn("http://127.0.0.1:11434/v1", model="m", messages=[{"role": "user", "content": "x"}])]

    events = asyncio.run(_run())
    assert called == ["poe2_tree_search:A", "poe2_wiki_search:B"]
    assert events[-1]["type"] == "_turn_result"


def test_tool_call_index_keeps_fragments_of_one_call_together():
    acc: dict = {}
    first = {"index": None, "id": "a", "function": {"name": "poe2_tree_search", "arguments": "{\"q"}}
    acc[local_llm._tool_call_index(first, acc)] = {"id": "a", "type": "function", "function": {"name": "poe2_tree_search", "arguments": "{\"q"}}
    # A continuation fragment (no id, no name) stays on the same call.
    assert local_llm._tool_call_index({"function": {"arguments": "\": 1}"}}, acc) == 0
    assert local_llm._tool_call_index({"index": 3, "function": {}}, acc) == 3


@pytest.mark.anyio
async def test_local_respec_tool_measures_and_hands_the_plan_to_the_chat(monkeypatch):
    """The local provider has no shell for the passive-respec command: its own tool must do the same."""
    build_id = "a" * 40
    asked: dict = {}

    def fake_respec(xml, _engine, **options):
        asked.update(options, xml=xml)
        return {"ok": True, "remove": [], "add": [{"id": "1"}]}

    monkeypatch.setattr(local_llm_tools, "stored_build_xml", lambda bid: ("<x/>", None) if bid == build_id else ("", {"error": "no"}))
    monkeypatch.setattr(local_llm_tools, "passive_respec", fake_respec)
    assert "poe2_passive_respec" in {t["function"]["name"] for t in local_llm.get_local_llm_tools()}
    result = await local_llm.dispatch_local_tool(
        "poe2_passive_respec", {"build_id": build_id, "mode": "next", "goal": "bogus", "points": 99}
    )
    assert result["build_id"] == build_id
    assert (asked["mode"], asked["goal"], asked["points"]) == ("next", "no_loss", 15)
    assert passive_respec.take_chat_result(build_id) == result
    assert await local_llm.dispatch_local_tool("poe2_passive_respec", {"build_id": "nope"}) == {"error": "no"}


def test_local_provider_shows_its_respec_plan_and_never_sees_the_shell_command(monkeypatch, tmp_path):
    """As the main provider or the fallback: it cannot run commands, and its own tool only knows the build id."""
    from app.sessions import SessionStore

    store = SessionStore(db_path=tmp_path / "sessions.db")
    build = {"title": "B", "url": "pob2-local://x", "items": [], "pob_xml_path": str(tmp_path / "b.xml")}
    sid = store.create_session(loaded_build=build)["id"]
    plan = {"ok": True, "remove": [{"id": "1", "name": "N1"}], "add": [], "summary": "refund 1"}
    seen: list[str] = []

    async def cli_turn(**kw):
        seen.append(json.dumps(kw["messages"]))
        passive_respec.remember_for_chat("b", plan)
        yield {"type": "token", "text": "Answer."}
        yield {"type": "_turn_result", "conversation_id": "", "response": "Answer.", "streamed_any_delta": True}

    async def run():
        return [e async for e in agent.stream_poe2_chat(
            history=[{"role": "user", "content": "what should I respec?"}], session_id=sid, loaded_build=build,
        )]

    monkeypatch.setattr(agent, "session_store", store)
    monkeypatch.setattr(agent, "get_settings", lambda: Settings(_env_file=None, cli_provider="ollama"))
    monkeypatch.setattr(agent, "is_local_llm_reachable", lambda *a, **k: True)
    monkeypatch.setattr(agent, "_run_cli_turn", cli_turn)
    events = asyncio.run(run())
    assert [e["plan"] for e in events if e["type"] == "passive_plan"] == [plan]
    assert "poe2_passive_respec" in seen[0] and "passive-respec --session" not in seen[0]


def test_native_ollama_keeps_every_tool_call_across_chunks(monkeypatch):
    """Native Ollama may split calls across chunks; a later chunk must not overwrite an earlier call."""
    recorded: list[dict] = []
    responses = [
        _FakeStreamResponse(
            200,
            [
                json.dumps({"message": {"content": "", "tool_calls": [
                    {"function": {"name": "poe2_tree_search", "arguments": {"query": "A"}}},
                    {"function": {"name": "poe2_tree_search", "arguments": {"query": "B"}}},
                ]}, "done": False}),
                json.dumps({"message": {"content": "", "tool_calls": [
                    {"function": {"name": "poe2_tree_search", "arguments": {"query": "C"}}},
                ]}, "done": False}),
                json.dumps({"done": True}),
            ],
        ),
        _FakeStreamResponse(200, [json.dumps({"message": {"content": "Done."}, "done": False}), json.dumps({"done": True})]),
    ]
    monkeypatch.setattr(local_llm.httpx, "AsyncClient", lambda **kw: _FakeAsyncClient(responses, recorded, **kw))
    queries: list[str] = []

    async def fake_dispatch(name, args):
        queries.append(args.get("query"))
        return {"ok": True}

    monkeypatch.setattr(local_llm, "dispatch_local_tool", fake_dispatch)

    async def _run():
        return [
            ev
            async for ev in local_llm.run_ollama_turn(
                "http://127.0.0.1:11434/v1",
                model="qwen2.5-coder:14b",
                messages=[{"role": "user", "content": "hi"}],
                use_native_ollama=True,
            )
        ]

    events = asyncio.run(_run())
    assert sorted(queries) == ["A", "B", "C"]
    # The assistant turn echoed back to Ollama carries the calls (arguments as objects).
    history = recorded[1]["messages"]
    assistant = next(m for m in history if m["role"] == "assistant")
    assert [c["function"]["arguments"]["query"] for c in assistant["tool_calls"]] == ["A", "B", "C"]
    assert all(m.get("tool_name") == "poe2_tree_search" for m in history if m["role"] == "tool")
    assert events[-1]["type"] == "_turn_result"


def test_extract_text_tool_calls_accepts_string_args_parameters_and_function_wrapper():
    allowed = {"poe2_tree_search"}
    as_string = local_llm._extract_text_tool_calls(
        '{"name": "poe2_tree_search", "arguments": "{\\"query\\": \\"Acrobatics\\"}"}', allowed
    )
    assert json.loads(as_string[0]["function"]["arguments"]) == {"query": "Acrobatics"}

    as_parameters = local_llm._extract_text_tool_calls(
        '{"name": "poe2_tree_search", "parameters": {"query": "Iron Reflexes"}}', allowed
    )
    assert json.loads(as_parameters[0]["function"]["arguments"]) == {"query": "Iron Reflexes"}

    wrapped = local_llm._extract_text_tool_calls(
        '{"function": {"name": "poe2_tree_search", "arguments": {"query": "X"}}}', allowed
    )
    assert wrapped and wrapped[0]["function"]["name"] == "poe2_tree_search"

    assert local_llm._extract_text_tool_calls('{"name": "poe2_tree_search", "arguments": "not json"}', allowed) == []


def test_inline_code_reply_is_not_buffered_like_a_tool_call():
    assert local_llm._could_be_text_tool_call("`") is True
    assert local_llm._could_be_text_tool_call("``") is True
    assert local_llm._could_be_text_tool_call("```json\n{") is True
    assert local_llm._could_be_text_tool_call("`Frost Bomb` is your best") is False


def test_local_llm_status_tolerates_malformed_sizes(monkeypatch):
    class _Resp:
        status_code = 200

        def json(self):
            return {"models": [{"name": "qwen", "size_vram": "n/a", "size": 4.5e9}, {"name": "gemma", "size": float("inf")}]}

    class _Client:
        def __init__(self, **_kw): pass
        def __enter__(self): return self
        def __exit__(self, *_a): return False
        def get(self, _url): return _Resp()

    monkeypatch.setattr(local_llm.httpx, "Client", _Client)
    status = local_llm.get_local_llm_status("http://127.0.0.1:11434/v1")
    assert status["reachable"] is True
    assert status["loaded_models"][0]["size_vram_bytes"] == 0
    assert [model["size_bytes"] for model in status["loaded_models"]] == [4_500_000_000, 0]


def _feed(deltas: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Accumulate deltas the same way run_ollama_turn does."""
    acc_all: dict[int, dict[str, Any]] = {}
    for tc in deltas:
        idx = local_llm._tool_call_index(tc, acc_all)
        acc = acc_all.setdefault(idx, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
        if tc.get("id"):
            acc["id"] = tc["id"]
        fn = tc.get("function") or {}
        if fn.get("name") and acc["function"]["name"] != fn["name"]:
            acc["function"]["name"] += fn["name"]
        if fn.get("arguments"):
            acc["function"]["arguments"] += fn["arguments"]
    return acc_all


def test_repeated_name_on_every_fragment_stays_one_call():
    acc = _feed(
        [
            {"function": {"name": "poe2_wiki_search", "arguments": '{"query": '}},
            {"function": {"name": "poe2_wiki_search", "arguments": '"Spirit"}'}},
        ]
    )
    assert len(acc) == 1
    assert acc[0]["function"]["name"] == "poe2_wiki_search"
    assert json.loads(acc[0]["function"]["arguments"]) == {"query": "Spirit"}


def test_same_tool_twice_as_whole_calls_stays_two_calls():
    acc = _feed(
        [
            {"function": {"name": "poe2_wiki_search", "arguments": '{"query": "Spirit"}'}},
            {"function": {"name": "poe2_wiki_search", "arguments": '{"query": "Armour"}'}},
        ]
    )
    assert [json.loads(c["function"]["arguments"])["query"] for c in acc.values()] == ["Spirit", "Armour"]


def test_same_id_on_fragments_stays_one_call():
    acc = _feed(
        [
            {"id": "c1", "function": {"name": "poe2_tree_search", "arguments": '{"q'}},
            {"id": "c1", "function": {"name": "poe2_tree_search", "arguments": 'uery": "Hub"}'}},
        ]
    )
    assert len(acc) == 1
    assert acc[0]["function"]["name"] == "poe2_tree_search"


def test_settings_endpoint_reports_local_and_cloud_tiers(monkeypatch):
    app = FastAPI()
    app.include_router(app_settings.router)
    client = TestClient(app)

    local_cfg = Settings(
        _env_file=None,
        cli_provider="ollama",
        ollama_base_url="http://127.0.0.1:11434/v1",
        ollama_auto_model="qwen2.5-coder:14b",
        context_profile="compact",
    )
    monkeypatch.setattr(app_settings, "get_settings", lambda: local_cfg)
    monkeypatch.setattr(app_settings.shutil, "which", lambda name: name)
    cli_local = client.get("/api/settings").json()["cli"]
    assert cli_local["tier"] == "local"
    assert cli_local["active_models"]["auto"] == "qwen2.5-coder:14b"
    assert cli_local["base_url"] == "http://127.0.0.1:11434/v1"
    assert cli_local["context_profile"] == "compact"

    cloud_cfg = Settings(_env_file=None, cli_provider="agy")
    monkeypatch.setattr(app_settings, "get_settings", lambda: cloud_cfg)
    cli_cloud = client.get("/api/settings").json()["cli"]
    assert cli_cloud["tier"] == "cloud_cli"
    assert cli_cloud["base_url"] == ""
    assert cli_cloud["active_models"]["auto"] == cloud_cfg.agy_auto_model


def test_ollama_drops_poisoned_json_prior_turns():
    history = [
        {"role": "user", "content": "rate my build"},
        {"role": "assistant", "content": '{"name": "poe2_wiki_search", "arguments": {"query": "test"}}'},
        {"role": "assistant", "content": '```json\n{"name": "poe2_tree_search", "arguments": {}}\n```'},
        {"role": "assistant", "content": "Your Fire Resistance is 72%."},
        {"role": "user", "content": "What next?"},
    ]
    msgs = agent._build_ollama_messages(history, sources_mode="wiki_only")
    assistant_msgs = [m["content"] for m in msgs if m["role"] == "assistant"]
    assert assistant_msgs == ["Your Fire Resistance is 72%."]


def test_local_llm_vram_status_unload_and_auto_unload_on_switch(monkeypatch):
    from app import local_llm

    calls: list[tuple[str, str, dict | None]] = []

    class FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get(self, url: str):
            calls.append(("GET", url, None))
            return FakeResp(
                200,
                {
                    "models": [
                        {
                            "name": "qwen2.5-coder:14b",
                            "size": 9 * 1024**3,
                            "size_vram": int(9.0 * 1024**3),
                            "expires_at": "2026-12-20T20:00:00Z",
                        }
                    ]
                },
            )

        def post(self, url: str, json: dict | None = None):
            calls.append(("POST", url, json))
            return FakeResp(200, {"done": True})

    monkeypatch.setattr(local_llm.httpx, "Client", FakeClient)
    status = local_llm.get_local_llm_status("http://127.0.0.1:11434/v1")
    assert status["reachable"] is True
    assert status["loaded_count"] == 1
    assert status["vram_gb"] == 9.0
    assert status["loaded_models"][0]["name"] == "qwen2.5-coder:14b"

    unloaded = local_llm.unload_local_llm_models("http://127.0.0.1:11434/v1")
    assert unloaded["unloaded"] == ["qwen2.5-coder:14b"]
    assert ("POST", "http://127.0.0.1:11434/api/generate", {"model": "qwen2.5-coder:14b", "keep_alive": 0}) in calls

    # Switching away from ollama in PUT /api/settings auto-unloads VRAM
    app = FastAPI()
    app.include_router(app_settings.router)
    client = TestClient(app)
    cfg = Settings(_env_file=None, cli_provider="ollama", ollama_base_url="http://127.0.0.1:11434/v1")
    unload_calls: list[str] = []
    monkeypatch.setattr(app_settings, "get_settings", lambda: cfg)
    monkeypatch.setattr(app_settings, "save_setting", lambda k, v: setattr(cfg, k, v) if k == "cli_provider" else None)
    monkeypatch.setattr(app_settings, "apply_saved_cli_choices", lambda: None)
    monkeypatch.setattr(app_settings, "_cli_installed", lambda _c: True)
    monkeypatch.setattr(app_settings, "get_local_llm_status", lambda *_a, **_k: {"reachable": True, "loaded_count": 0, "vram_bytes": 0, "vram_gb": 0.0, "loaded_models": []})
    monkeypatch.setattr(app_settings, "unload_local_llm_models", lambda url, **_k: unload_calls.append(url) or {"unloaded": []})
    resp = client.put("/api/settings", json={"cli_provider": "agy"})
    assert resp.status_code == 200
    assert unload_calls == ["http://127.0.0.1:11434/v1"]


def test_a_mistyped_server_address_is_reported_like_a_server_that_is_off():
    address = "http://[::1"
    assert local_llm.get_local_llm_status(address)["reachable"] is False
    assert local_llm.unload_local_llm_models(address, model="qwen3")["errors"]

    async def turn():
        return [event async for event in local_llm.run_ollama_turn(address, model="qwen3", prompt="hi", use_tools=False)]

    (event,) = asyncio.run(turn())
    assert event["type"] == "_turn_error" and "Could not reach local LLM" in event["message"]


def test_tool_arguments_sent_as_an_object_are_read_like_text():
    calls: dict = {}
    part = {"id": "a", "function": {"name": "poe2_tree_search", "arguments": {"query": "life"}}}
    local_llm._OpenAiApi("http://x/v1", "m").read_line(_sse({"choices": [{"delta": {"tool_calls": [part]}}]}), calls, {})
    assert calls[0]["function"] == {"name": "poe2_tree_search", "arguments": '{"query": "life"}'}


@pytest.mark.parametrize("odd", [5, True, "text", [None], [[]], [3], {"a": 1}, {"tool_calls": 5}, {"tool_calls": [{"function": 5}]}])
def test_an_answer_of_the_wrong_shape_never_ends_the_turn(odd):
    openai, ollama = local_llm._OpenAiApi("http://x/v1", "m"), local_llm._OllamaApi("http://x", "m", 1024)
    for chunk in ({"choices": odd}, {"choices": [{"delta": odd}]}, {"choices": [{"delta": {"content": odd, "tool_calls": odd}}]}):
        assert isinstance(openai.read_line(_sse(chunk), {}, {}), str)
    for chunk in ({"message": odd}, {"message": {"content": odd, "tool_calls": odd}}):
        assert isinstance(ollama.read_line(json.dumps(chunk), {}, {}), str)
