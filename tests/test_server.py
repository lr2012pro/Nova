import os
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def make_client(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    db_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("NOVA_DATABASE_URL", db_url)
    monkeypatch.setenv("NOVA_SECRET_KEY", "test-secret")
    monkeypatch.setenv("NOVA_LLM_BASE_URL", "")
    monkeypatch.setenv("NOVA_LLM_PROVIDER", "mock")
    monkeypatch.setenv("NOVA_OLLAMA_WARM_MODELS", "false")

    # Fresh imports with env; avoid clearing global metadata across tests.
    for m in list(__import__('sys').modules):
        if m == "app" or m.startswith("app."):
            __import__('sys').modules.pop(m, None)

    from app.config import settings  # noqa: F401
    from app.db import Base
    from app import main
    # ensure clean schema for this DB
    engine = create_engine(db_url, connect_args={"check_same_thread": False}, future=True)
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    return TestClient(main.app)


def auth_headers(client):
    r = client.post("/v1/auth/register", json={"email": "test@example.com", "name": "Test", "password": "password123"})
    assert r.status_code == 200
    r = client.post("/v1/auth/login", json={"email": "test@example.com", "password": "password123"})
    assert r.status_code == 200
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_auth_and_me(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    h = auth_headers(client)
    r = client.get("/v1/auth/me", headers=h)
    assert r.status_code == 200
    assert r.json()["email"] == "test@example.com"


def test_chat_creates_conversation_and_message(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    h = auth_headers(client)
    r = client.post("/v1/chat", headers=h, json={"message": "Hello Nova", "mode": "text"})
    assert r.status_code == 200
    data = r.json()
    assert data["conversation_id"] > 0
    assert data["message"]["role"] == "assistant"
    assert "Nova" in data["message"]["content"]

    r2 = client.get("/v1/conversations", headers=h)
    assert r2.status_code == 200
    assert len(r2.json()) == 1


def test_device_plan_and_report(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    h = auth_headers(client)
    r = client.post("/v1/device/plan", headers=h, json={"goal": "Go to Notes and look for tomato soup recipe"})
    assert r.status_code == 200
    plan = r.json()
    assert plan["actions"]
    types = [a["type"] for a in plan["actions"]]
    assert "open_app" in types
    assert "search_notes" in types

    r2 = client.post("/v1/device/report", headers=h, json={"plan": plan, "status": "completed", "result": {"opened": True}})
    assert r2.status_code == 200
    assert r2.json()["status"] == "completed"


def test_update_plan_and_schedule(tmp_path, monkeypatch):
    client = make_client(tmp_path, monkeypatch)
    h = auth_headers(client)
    r = client.post("/v1/updates", headers=h, json={"action": "check", "note": "nightly"})
    assert r.status_code == 200
    assert r.json()["requested_action"] == "check"

    r2 = client.post("/v1/updates", headers=h, json={"action": "schedule_overnight"})
    assert r2.status_code == 200
    job = r2.json()
    assert job["scheduled_for"]
    assert job["requires_approval"] is True
