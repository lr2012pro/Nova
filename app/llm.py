from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import AsyncIterator, Dict, List

import httpx

from .config import settings

log = logging.getLogger("nova.llm")

FALLBACK_SYSTEM = "You are Nova, a helpful, safe AI assistant for Voltic Apex. Be clear and concise."
FALLBACK_CODER_SYSTEM = (
    "You are a local coding assistant. Provide correct, practical programming help. "
    "Do not claim to have executed code or modified files."
)
FALLBACK_CODING_KEYWORDS = (
    "code", "coding", "python", "javascript", "typescript", "java", "c++", "bash",
    "script", "function", "class", "debug", "bug", "traceback", "compile", "api",
    "json", "sql", "html", "css", "refactor", "pytest", "git", "docker",
)


class LLMProvider:
    name = "base"

    def route_for(self, messages: List[Dict[str, str]]) -> str:
        return "ai"

    def model_for(self, messages: List[Dict[str, str]]) -> str:
        return getattr(self, "model", "")

    async def chat(self, messages: List[Dict[str, str]], stream: bool = False) -> str:
        raise NotImplementedError

    async def stream_chat(self, messages: List[Dict[str, str]]) -> AsyncIterator[str]:
        text = await self.chat(messages, stream=False)
        for chunk in _chunk_text(text):
            yield chunk

    async def warm(self) -> None:
        return None


class MockProvider(LLMProvider):
    name = "mock"
    model = "mock"

    async def chat(self, messages: List[Dict[str, str]], stream: bool = False) -> str:
        last = messages[-1]["content"] if messages else ""
        return (
            "Nova (mock mode — no LLM endpoint configured): I received your message. "
            f"You said: \"{last[:400]}\". Configure NOVA_LLM_PROVIDER=ollama-jarvis for local Ollama responses."
        )


class OpenAICompatibleProvider(LLMProvider):
    name = "openai-compatible"

    def __init__(self, base_url: str, api_key: str, model: str, timeout: int = 60):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def _headers(self):
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    async def chat(self, messages: List[Dict[str, str]], stream: bool = False) -> str:
        url = f"{self.base_url}/chat/completions"
        payload = {"model": self.model, "messages": messages, "stream": False}
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await client.post(url, headers=self._headers(), json=payload)
            r.raise_for_status()
            data = r.json()
        return (((data.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""

    async def stream_chat(self, messages: List[Dict[str, str]]) -> AsyncIterator[str]:
        url = f"{self.base_url}/chat/completions"
        payload = {"model": self.model, "messages": messages, "stream": True}
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream("POST", url, headers=self._headers(), json=payload) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                        delta = (((obj.get("choices") or [{}])[0].get("delta") or {}).get("content"))
                        if delta:
                            yield delta
                    except Exception:
                        continue


class OllamaJarvisProvider(LLMProvider):
    """Local Ollama with JARVIS's binary coding routing; both models kept resident."""

    name = "ollama-jarvis-routing"

    def __init__(
        self,
        base_url: str,
        ai_model: str,
        coder_model: str,
        timeout: int = 120,
        num_ctx: int = 2048,
        keep_alive: int = -1,
        jarvis_dir: str | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.ai_model = ai_model
        self.coder_model = coder_model
        self.timeout = timeout
        self.num_ctx = num_ctx
        self.keep_alive = keep_alive
        self.jarvis_dir = Path(jarvis_dir or settings.jarvis_dir).expanduser()
        self._looks_like_coding = self._load_coding_detector()
        self._prompts = self._load_prompts()

    def _load_coding_detector(self):
        """Import JARVIS's router.looks_like_coding_request; fall back if unavailable."""
        root = str(self.jarvis_dir.resolve())
        if root not in sys.path:
            sys.path.insert(0, root)
        try:
            from router import looks_like_coding_request  # type: ignore
            return looks_like_coding_request
        except Exception:
            return self._fallback_coding

    @staticmethod
    def _fallback_coding(command: str) -> bool:
        lower = (command or "").lower()
        score = sum(1 for kw in FALLBACK_CODING_KEYWORDS if kw in lower)
        return score >= 2 or (score == 1 and any(w in lower for w in ("write", "fix", "debug", "implement", "example")))

    def _load_prompts(self) -> dict[str, str]:
        try:
            import ai_client  # type: ignore
            return {
                "ai": getattr(ai_client, "GENERAL_SYSTEM", FALLBACK_SYSTEM),
                "coder": getattr(ai_client, "CODER_SYSTEM", FALLBACK_CODER_SYSTEM),
            }
        except Exception:
            return {"ai": FALLBACK_SYSTEM, "coder": FALLBACK_CODER_SYSTEM}

    def route_for(self, messages: List[Dict[str, str]]) -> str:
        """Binary routing only: coding -> coder, everything else -> ai. No command/tool routes."""
        last = ""
        for m in reversed(messages):
            if m.get("role") == "user" and (m.get("content") or "").strip():
                last = m["content"]
                break
        if not last:
            last = messages[-1]["content"] if messages else ""
        try:
            return "coder" if self._looks_like_coding(last) else "ai"
        except Exception:
            return "ai"

    def model_for(self, messages: List[Dict[str, str]]) -> str:
        return self.coder_model if self.route_for(messages) == "coder" else self.ai_model

    def _prepare(self, messages: List[Dict[str, str]]) -> tuple[str, List[Dict[str, str]]]:
        route = self.route_for(messages)
        model = self.coder_model if route == "coder" else self.ai_model
        system = self._prompts.get(route, FALLBACK_SYSTEM)
        # Cap context like JARVIS desktop agent to avoid Ollama 400 context errors,
        # while always preserving the most recent user message (the routed request).
        last_user_idx = -1
        for i in range(len(messages) - 1, -1, -1):
            m = messages[i]
            if m.get("role") == "user" and (m.get("content") or "").strip():
                last_user_idx = i
                break
        history = []
        prior = messages[:last_user_idx] if last_user_idx >= 0 else messages
        for m in prior[-11:]:
            role = m.get("role")
            content = (m.get("content") or "").strip()
            if role in {"user", "assistant"} and content:
                history.append({"role": role, "content": content[:3000]})
        if last_user_idx >= 0:
            history.append({"role": "user", "content": (messages[last_user_idx].get("content") or "").strip()[:3000]})
        while history and history[-1]["role"] != "user":
            history.pop()
        if not history:
            history = [{"role": "user", "content": ""}]
        # Preserve caller-supplied system context (e.g. cross-chat memory block)
        # alongside the JARVIS system prompt used for this route.
        extra_system = []
        for m in messages:
            if m.get("role") != "system":
                continue
            part = (m.get("content") or "").strip()
            for base in (FALLBACK_SYSTEM, FALLBACK_CODER_SYSTEM):
                if part.startswith(base):
                    part = part[len(base):].strip()
            if part and part not in extra_system:
                extra_system.append(part[:2500])
        if extra_system:
            system = system + "\n\n" + "\n\n".join(extra_system)
        return model, [{"role": "system", "content": system}] + history

    def _payload(self, messages: List[Dict[str, str]], stream: bool) -> dict:
        model, prepared = self._prepare(messages)
        return {
            "model": model,
            "messages": prepared,
            "stream": stream,
            "keep_alive": self.keep_alive,
            "options": {"num_ctx": self.num_ctx},
        }

    @staticmethod
    def _check(r: httpx.Response, model: str) -> None:
        if not r.is_success:
            raise RuntimeError(f"Ollama {model} HTTP {r.status_code}: {(r.text or '')[:500]}")

    async def chat(self, messages: List[Dict[str, str]], stream: bool = False) -> str:
        payload = self._payload(messages, stream=False)
        url = f"{self.base_url}/api/chat"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                r = await client.post(url, json=payload)
        except httpx.HTTPError as e:
            raise RuntimeError(f"Ollama request failed ({url}): {e}") from e
        self._check(r, payload["model"])
        try:
            data = r.json()
        except Exception:
            raise RuntimeError(f"Ollama returned invalid JSON: {(r.text or '')[:300]}")
        return ((data.get("message") or {}).get("content") or "").strip()

    async def stream_chat(self, messages: List[Dict[str, str]]) -> AsyncIterator[str]:
        payload = self._payload(messages, stream=True)
        url = f"{self.base_url}/api/chat"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream("POST", url, json=payload) as r:
                    self._check(r, payload["model"])
                    async for line in r.aiter_lines():
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                        except Exception:
                            continue
                        delta = ((obj.get("message") or {}).get("content") or "")
                        if delta:
                            yield delta
                        if obj.get("error"):
                            raise RuntimeError(str(obj["error"]))
                        if obj.get("done"):
                            break
        except httpx.HTTPError as e:
            raise RuntimeError(f"Ollama request failed ({url}): {e}") from e

    async def warm(self) -> None:
        """Load and keep both routing models resident so first request has no model startup."""
        url = f"{self.base_url}/api/chat"
        payload = {
            "messages": [{"role": "user", "content": "hi"}],
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {"num_ctx": self.num_ctx},
        }

        async def load(model: str):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    r = await client.post(url, json={**payload, "model": model})
                if r.is_success:
                    log.info("Ollama warm model ready: %s", model)
                else:
                    log.warning("Ollama warm model %s HTTP %s: %s", model, r.status_code, (r.text or "")[:200])
            except Exception as e:
                log.warning("Ollama warm model %s failed: %s", model, e)

        await asyncio.gather(load(self.ai_model), load(self.coder_model))


def get_provider() -> LLMProvider:
    provider = (settings.llm_provider or "ollama-jarvis").lower().strip()
    if provider == "mock":
        return MockProvider()
    if provider == "openai-compatible":
        return OpenAICompatibleProvider(
            settings.llm_base_url,
            settings.llm_api_key,
            settings.llm_model,
            settings.llm_timeout_seconds,
        )
    return OllamaJarvisProvider(
        settings.ollama_url,
        settings.ollama_ai_model,
        settings.ollama_coder_model,
        settings.llm_timeout_seconds,
        settings.ollama_num_ctx,
        settings.ollama_keep_alive,
        settings.jarvis_dir,
    )


def _chunk_text(text: str, size: int = 40):
    for i in range(0, len(text), size):
        yield text[i:i + size]
