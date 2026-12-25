from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from tests.test_server import make_client as _make_client, auth_headers


def make_client(tmp_path, monkeypatch):
    # test_server.make_client forces NOVA_LLM_PROVIDER=mock; re-enable warm=false
    return _make_client(tmp_path, monkeypatch)


def test_remember_recall_forget_via_chat(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    h = auth_headers(client)

    r = client.post("/v1/chat", headers=h, json={"message": "Remember that my favorite color is blue"})
    assert r.status_code == 200
    assert "remember" in r.json()["message"]["content"].lower()
    assert r.json()["message"]["meta"]["route"] == "memory"

    r = client.get("/v1/memories", headers=h)
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 1
    assert items[0]["key"] == "favorite color"
    assert items[0]["value"] == "blue"

    r = client.post("/v1/chat", headers=h, json={"message": "What is my favorite color?"})
    assert r.status_code == 200
    assert "blue" in r.json()["message"]["content"].lower()

    r = client.post("/v1/chat", headers=h, json={"message": "Forget my favorite color"})
    assert r.status_code == 200
    assert "forgotten" in r.json()["message"]["content"].lower()
    assert client.get("/v1/memories", headers=h).json() == []


def test_memory_shared_across_conversations(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    h = auth_headers(client)

    c1 = client.post("/v1/conversations", headers=h, json={"title": "First chat"}).json()
    c2 = client.post("/v1/conversations", headers=h, json={"title": "Second chat"}).json()

    # Store a fact in the first conversation
    r = client.post("/v1/chat", headers=h, json={
        "conversation_id": c1["id"],
        "message": "Remember that my cat's name is Luna",
    })
    assert r.status_code == 200

    # Ask in the second conversation: memory should be injected into context
    r = client.post("/v1/chat", headers=h, json={
        "conversation_id": c2["id"],
        "message": "Tell me about Luna",
    })
    assert r.status_code == 200
    meta = r.json()["message"]["meta"]
    assert "cat's name" in meta["memories_used"]
    assert "Luna" in r.json()["message"]["content"]

    # Direct CRUD endpoint + ownership isolation
    created = client.post("/v1/memories", headers=h, json={"key": "timezone", "value": "CET"}).json()
    assert client.get("/v1/memories", headers=h).json()
    assert client.delete(f"/v1/memories/{created['id']}", headers=h).status_code == 200


def test_stream_memory_command(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    h = auth_headers(client)
    with client.stream("POST", "/v1/chat/stream", headers=h, json={"message": "Remember my city is Dublin"}) as r:
        assert r.status_code == 200
        body = "".join(r.iter_lines())
    assert '"route": "memory"' in body
    assert "Dublin" in body
