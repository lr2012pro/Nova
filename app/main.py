import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .db import Base, engine
from .llm import get_provider
from .routers import auth, conversations, chat, device, updates, memories

Base.metadata.create_all(bind=engine)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.llm_provider.lower().strip() == "ollama-jarvis" and settings.ollama_warm_models:
        # Warm both routing models in the background so startup stays fast.
        asyncio.create_task(get_provider().warm())
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list() or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(conversations.router)
app.include_router(chat.router)
app.include_router(device.router)
app.include_router(updates.router)
app.include_router(memories.router)


@app.get("/health")
def health():
    return {"ok": True, "service": settings.app_name, "env": settings.env}


@app.get("/")
def root():
    return {
        "name": settings.app_name,
        "status": "ok",
        "docs": "/docs",
        "notes": "Nova server foundation. Configure NOVA_LLM_BASE_URL for real model responses.",
    }
