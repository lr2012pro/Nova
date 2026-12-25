import asyncio
from pathlib import Path

from app.llm import OllamaJarvisProvider


def make_provider():
    jarvis_dir = str(Path(__file__).resolve().parents[4])
    return OllamaJarvisProvider(
        base_url="http://127.0.0.1:11434",
        ai_model="qwen2.5:1.5b",
        coder_model="qwen2.5-coder:1.5b",
        jarvis_dir=jarvis_dir,
        keep_alive=-1,
    )


def test_binary_routing_coding_vs_general():
    p = make_provider()
    assert p.route_for([{"role": "user", "content": "Write a Python function to parse JSON"}]) == "coder"
    assert p.model_for([{"role": "user", "content": "Write a Python function to parse JSON"}]) == "qwen2.5-coder:1.5b"

    for text in [
        "What is the weather today?",
        "Explain how photosynthesis works",
        "Translate hello to Spanish",  # no separate translator route
        "Remember my favorite color",  # no command route
    ]:
        assert p.route_for([{"role": "user", "content": text}]) == "ai"
        assert p.model_for([{"role": "user", "content": text}]) == "qwen2.5:1.5b"


def test_payload_keeps_model_warm_and_caps_context():
    p = make_provider()
    messages = [
        {"role": "user", "content": "filler " * 1000},
    ] * 30 + [{"role": "user", "content": "Fix this bug in my Python script"}]
    payload = p._payload(messages, stream=True)
    assert payload["model"] == "qwen2.5-coder:1.5b"
    assert payload["keep_alive"] == -1
    assert payload["stream"] is True
    assert payload["options"]["num_ctx"] == 2048
    assert len(payload["messages"]) <= 13
    assert all(len(m["content"]) <= 3000 for m in payload["messages"])


def test_payload_preserves_cross_chat_memory_context():
    p = make_provider()
    messages = [
        {"role": "system", "content": "You are Nova, a helpful, safe AI assistant for Voltic Apex. Be clear and concise.\n\n[Cross-chat memory — facts the user shared in previous conversations; use when relevant, do not contradict or invent:]\n- favorite color: teal\n"},
        {"role": "user", "content": "What color should I paint my room?"},
    ]
    payload = p._payload(messages, stream=False)
    sys_msg = payload["messages"][0]
    assert sys_msg["role"] == "system"
    assert "favorite color: teal" in sys_msg["content"]
    assert sys_msg["content"].count("You are Nova") == 1


def test_warm_loads_both_models(monkeypatch):
    p = make_provider()
    calls = []

    class FakeResponse:
        status_code = 200
        is_success = True

        def json(self):
            return {"message": {"content": "hi"}}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, json):
            calls.append((url, json))
            return FakeResponse()

    monkeypatch.setattr("app.llm.httpx.AsyncClient", FakeClient)
    asyncio.run(p.warm())
    models = {c[1]["model"] for c in calls}
    assert models == {"qwen2.5:1.5b", "qwen2.5-coder:1.5b"}
    assert all(c[1]["keep_alive"] == -1 for c in calls)
    assert all(c[1]["options"]["num_ctx"] == 2048 for c in calls)
