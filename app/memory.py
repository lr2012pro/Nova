"""User-scoped cross-chat memory (SQLite) shared by all conversations."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import MemoryItem


def _norm_key(key: str) -> str:
    k = (key or "").strip().lower()
    k = re.sub(r"\s+", " ", k)
    return k.strip(" .,:;!?\"'")


def _cmp_key(key: str) -> str:
    k = _norm_key(key)
    k = re.sub(r"['’]s\b", "", k)
    k = k.replace("'", "").replace("’", "")
    k = re.sub(r"[^a-z0-9]+", " ", k)
    return re.sub(r"\s+", " ", k).strip()


def list_memories(db: Session, user_id: int) -> list[MemoryItem]:
    return list(db.scalars(
        select(MemoryItem).where(MemoryItem.user_id == user_id).order_by(MemoryItem.updated_at.desc())
    ).all())


def remember(db: Session, user_id: int, key: str, value: str) -> Optional[MemoryItem]:
    k = _norm_key(key)[:200]
    v = (value or "").strip()[:4000]
    if not k or not v:
        return None
    row = db.scalar(select(MemoryItem).where(MemoryItem.user_id == user_id, MemoryItem.key == k))
    if row:
        row.value = v
        row.updated_at = datetime.utcnow()
    else:
        row = MemoryItem(user_id=user_id, key=k, value=v)
        db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _find_row(db: Session, user_id: int, key: str) -> Optional[MemoryItem]:
    rows = list_memories(db, user_id)
    ck = _cmp_key(key)
    if not ck:
        return None
    for r in rows:
        if _cmp_key(r.key) == ck or _norm_key(key) == r.key:
            return r
    # fuzzy token overlap
    q = set(ck.split())
    best, best_score = None, 0
    for r in rows:
        t = set(_cmp_key(r.key).split())
        if not q or not t:
            continue
        score = len(q & t) / len(q | t)
        if score > best_score and score >= 0.5:
            best, best_score = r, score
    return best


def recall(db: Session, user_id: int, key: str) -> Optional[MemoryItem]:
    return _find_row(db, user_id, key)


def forget(db: Session, user_id: int, key: str) -> bool:
    row = _find_row(db, user_id, key)
    if not row:
        return False
    db.delete(row)
    db.commit()
    return True


def parse_memory_command(text: str) -> Optional[dict]:
    """Parse JARVIS-style remember/recall/forget commands from chat text."""
    original = (text or "").strip()
    lower = original.lower()
    if not original:
        return None

    if lower in {"list memories", "show memories", "what do you remember", "my memories"}:
        return {"action": "list"}

    if lower.startswith("remember "):
        content = original[9:].strip()
        m = re.match(r"^(?:that\s+)?(?:my\s+)?(.+?)\s+(?:is|as)\s+(.+)$", content, flags=re.I)
        if m and m.group(1).strip() and m.group(2).strip():
            return {"action": "remember", "key": m.group(1).strip(), "value": m.group(2).strip().strip(".! ")}
        parts = content.rsplit(" ", 1)
        if len(parts) == 2 and parts[0].strip() and parts[1].strip():
            return {"action": "remember", "key": parts[0].strip(), "value": parts[1].strip().strip(".! ")}
        return {"action": "usage"}

    for prefix in ("recall ", "what is my ", "what's my ", "do you remember my ", "do you remember "):
        if lower.startswith(prefix):
            key = original[len(prefix):].strip().rstrip("?!. ")
            if key:
                return {"action": "recall", "key": key}

    if lower.startswith("forget "):
        key = original[7:].strip().rstrip("?!. ")
        if key.lower().startswith("my "):
            key = key[3:].strip()
        if key:
            return {"action": "forget", "key": key}
        return {"action": "usage"}

    return None


def handle_memory_command(db: Session, user_id: int, cmd: dict) -> str:
    action = cmd.get("action")
    if action == "list":
        items = list_memories(db, user_id)
        if not items:
            return "I don't have any stored memories yet."
        lines = [f"Stored memories ({len(items)}):"] + [f"- {m.key}: {m.value}" for m in items]
        return "\n".join(lines)
    if action == "remember":
        key, value = cmd.get("key", ""), cmd.get("value", "")
        if remember(db, user_id, key, value):
            return f"I'll remember that your {_norm_key(key)} is {value.strip()}."
        return "Usage: remember <thing> <value> (e.g. remember favorite color blue)"
    if action == "recall":
        key = cmd.get("key", "")
        row = recall(db, user_id, key)
        if row:
            return f"Your {row.key} is {row.value}."
        return f"I don't remember your {_norm_key(key)} yet."
    if action == "forget":
        key = cmd.get("key", "")
        if forget(db, user_id, key):
            return f"I've forgotten your {_norm_key(key)}."
        return f"I didn't have anything stored for {_norm_key(key)}."
    return "Usage: remember <thing> <value>, recall <thing>, forget <thing>, or list memories"


def build_memory_context(db: Session, user_id: int, user_text: str, limit: int = 8) -> tuple[str, list[str]]:
    """Select relevant cross-chat memories for inclusion in the system prompt."""
    items = list_memories(db, user_id)
    if not items:
        return "", []
    q = set(re.findall(r"[a-z0-9]+", (user_text or "").lower()))
    scored = []
    for m in items:
        t = set(re.findall(r"[a-z0-9]+", (m.key + " " + m.value).lower()))
        score = len(q & t) / max(1, len(q)) if q else 0
        scored.append((score, m))
    scored.sort(key=lambda x: (-x[0], x[1].updated_at or datetime.min))
    chosen = [m for _, m in scored[:limit]]
    if not chosen:
        return "", []
    lines = [f"- {m.key}: {m.value}" for m in chosen]
    return ("[Cross-chat memory — facts the user shared in previous conversations; use when relevant, "
            "do not contradict or invent:]\n" + "\n".join(lines) + "\n\n"), [m.key for m in chosen]
