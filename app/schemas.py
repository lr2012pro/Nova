from __future__ import annotations
from datetime import datetime
from typing import Any, Literal, Optional, List
from pydantic import BaseModel, EmailStr, Field, ConfigDict


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserCreate(BaseModel):
    email: EmailStr
    name: str = ""
    password: str = Field(min_length=8, max_length=128)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: int
    email: EmailStr
    name: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConversationCreate(BaseModel):
    title: str = "New conversation"


class ConversationOut(BaseModel):
    id: int
    title: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MessageOut(BaseModel):
    id: int
    role: str
    content: str
    meta: Optional[dict[str, Any]] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MemoryIn(BaseModel):
    key: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=1, max_length=4000)


class MemoryOut(BaseModel):
    id: int
    key: str
    value: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ChatRequest(BaseModel):
    conversation_id: Optional[int] = None
    message: str = Field(min_length=1, max_length=8000)
    mode: Literal["text", "device"] = "text"
    client_context: dict[str, Any] = Field(default_factory=dict)


class ChatResponse(BaseModel):
    conversation_id: int
    message: MessageOut
    provider: str
    model: str
    mocked: bool = False


class DeviceAction(BaseModel):
    type: Literal[
        "open_app", "navigate_home", "back", "open_settings",
        "wait", "speak_status", "search_notes", "open_note_result", "report"
    ]
    target: Optional[str] = None
    query: Optional[str] = None
    package: Optional[str] = None
    seconds: Optional[float] = Field(default=None, ge=0, le=30)
    requires_confirmation: bool = False
    label: Optional[str] = None


class DevicePlanRequest(BaseModel):
    conversation_id: Optional[int] = None
    goal: str = Field(min_length=1, max_length=1000)
    context: dict[str, Any] = Field(default_factory=dict)


class DevicePlanOut(BaseModel):
    plan_id: str
    goal: str
    summary: str
    actions: List[DeviceAction]
    requires_confirmation: bool = False
    notes: List[str] = []


class DeviceReportIn(BaseModel):
    conversation_id: Optional[int] = None
    plan: dict[str, Any]
    status: Literal["pending", "running", "completed", "failed", "cancelled"]
    result: dict[str, Any] = Field(default_factory=dict)


class DeviceReportOut(BaseModel):
    id: int
    status: str
    result: Optional[dict[str, Any]] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UpdateRequest(BaseModel):
    action: Literal["check", "plan", "implement", "schedule_overnight", "status"] = "check"
    note: str = ""


class UpdateJobOut(BaseModel):
    id: int
    requested_action: str
    status: str
    plan: dict[str, Any]
    result: Optional[dict[str, Any]] = None
    requires_approval: bool
    approved: bool
    scheduled_for: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
