from __future__ import annotations

import json
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import select

from ..db import SessionLocal, get_db
from ..models import Conversation, Message, User
from ..schemas import ChatRequest, ChatResponse, MessageOut
from ..auth import get_current_user
from ..llm import get_provider
from ..memory import build_memory_context, handle_memory_command, parse_memory_command

router = APIRouter(prefix="/v1/chat", tags=["chat"])


def _ensure_conversation(db: Session, user: User, conversation_id: int | None, first_message: str) -> Conversation:
    if conversation_id:
        convo = db.get(Conversation, conversation_id)
        if not convo or convo.user_id != user.id:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return convo
    title = (first_message.strip().replace("\n", " ")[:60] or "New conversation")
    convo = Conversation(user_id=user.id, title=title)
    db.add(convo)
    db.commit()
    db.refresh(convo)
    return convo


def _save_user_message(db: Session, user: User, payload: ChatRequest) -> tuple[Conversation, Message]:
    convo = _ensure_conversation(db, user, payload.conversation_id, payload.message)
    user_msg = Message(conversation_id=convo.id, role="user", content=payload.message, meta={"mode": payload.mode})
    db.add(user_msg)
    db.commit()
    db.refresh(user_msg)
    convo.updated_at = datetime.utcnow()
    db.add(convo)
    db.commit()
    return convo, user_msg


def _save_assistant_message(db: Session, conversation_id: int, content: str, meta: dict) -> Message:
    assistant = Message(conversation_id=conversation_id, role="assistant", content=content, meta=meta)
    db.add(assistant)
    db.commit()
    db.refresh(assistant)
    return assistant


def _history(db: Session, conversation_id: int, user_id: int, user_text: str) -> tuple[list[dict], list[str]]:
    rows = db.scalars(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at.asc())).all()
    sys_text = "You are Nova, a helpful, safe AI assistant for Voltic Apex. Be clear and concise."
    mem_block, used_keys = build_memory_context(db, user_id, user_text)
    if mem_block:
        sys_text += "\n\n" + mem_block
    msgs = [{"role": "system", "content": sys_text}]
    for m in rows[-20:]:
        msgs.append({"role": m.role, "content": m.content})
    return msgs, used_keys


@router.post("", response_model=ChatResponse)
async def chat(payload: ChatRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    convo, _ = _save_user_message(db, user, payload)
    mem_cmd = parse_memory_command(payload.message)
    if mem_cmd:
        text = handle_memory_command(db, user.id, mem_cmd)
        meta = {"provider": "memory", "model": "memory", "route": "memory", "mocked": False}
        assistant = _save_assistant_message(db, convo.id, text, meta)
        return ChatResponse(
            conversation_id=convo.id,
            message=MessageOut.model_validate(assistant),
            provider="memory",
            model="memory",
            mocked=False,
        )

    provider = get_provider()
    messages, used_keys = _history(db, convo.id, user.id, payload.message)
    text = await provider.chat(messages)
    model = provider.model_for(messages)
    route = provider.route_for(messages)
    meta = {
        "provider": provider.name,
        "model": model,
        "route": route,
        "memories_used": used_keys,
        "mocked": provider.name == "mock",
    }
    assistant = _save_assistant_message(db, convo.id, text, meta)
    return ChatResponse(
        conversation_id=convo.id,
        message=MessageOut.model_validate(assistant),
        provider=provider.name,
        model=model,
        mocked=provider.name == "mock",
    )


@router.post("/stream")
async def chat_stream(payload: ChatRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    convo, _ = _save_user_message(db, user, payload)
    convo_id = convo.id
    user_id = user.id
    mem_cmd = parse_memory_command(payload.message)
    if mem_cmd:
        text = handle_memory_command(db, user_id, mem_cmd)
        meta = {"provider": "memory", "model": "memory", "route": "memory", "mocked": False}

        def memory_gen():
            yield _sse({"type": "meta", "conversation_id": convo_id, **meta})
            yield _sse({"type": "delta", "text": text})
            with SessionLocal() as gen_db:
                assistant = _save_assistant_message(gen_db, convo_id, text, meta)
            yield _sse({"type": "done", "conversation_id": convo_id, "message_id": assistant.id})

        return StreamingResponse(memory_gen(), media_type="text/event-stream")

    provider = get_provider()
    messages, used_keys = _history(db, convo_id, user_id, payload.message)

    async def gen():
        model = provider.model_for(messages)
        route = provider.route_for(messages)
        yield _sse({
            "type": "meta",
            "conversation_id": convo_id,
            "provider": provider.name,
            "model": model,
            "route": route,
            "memories_used": used_keys,
            "mocked": provider.name == "mock",
        })
        full = []
        try:
            async for chunk in provider.stream_chat(messages):
                full.append(chunk)
                yield _sse({"type": "delta", "text": chunk})
        except Exception as e:
            err = f"\n[stream error: {e}]"
            full.append(err)
            yield _sse({"type": "error", "message": str(e)})
        text = "".join(full).strip()
        meta = {
            "provider": provider.name,
            "model": model,
            "route": route,
            "memories_used": used_keys,
            "mocked": provider.name == "mock",
        }
        with SessionLocal() as gen_db:
            assistant = _save_assistant_message(gen_db, convo_id, text, meta)
        yield _sse({"type": "done", "conversation_id": convo_id, "message_id": assistant.id})

    return StreamingResponse(gen(), media_type="text/event-stream")


def _sse(obj: dict) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"
