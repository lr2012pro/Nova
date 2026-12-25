from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path
from typing import List


class Settings(BaseSettings):
    app_name: str = "Nova Server"
    env: str = "dev"
    secret_key: str = "change-this-in-production"
    algorithm: str = "HS256"
    access_token_minutes: int = 120
    database_url: str = "sqlite:///./nova.db"
    cors_origins: str = "http://localhost:3000,http://10.0.2.2:8787,http://192.168.240.1:8787"

    # LLM provider: "ollama-jarvis" (default, local Ollama + JARVIS routing),
    # "openai-compatible", or "mock".
    llm_provider: str = "ollama-jarvis"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: int = 120

    # Local Ollama + JARVIS binary routing (coder vs general), both models kept warm
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_ai_model: str = "qwen2.5:1.5b"
    ollama_coder_model: str = "qwen2.5-coder:1.5b"
    ollama_num_ctx: int = 2048
    ollama_keep_alive: int = -1  # -1 keeps both models resident in Ollama ("Forever")
    ollama_warm_models: bool = True
    jarvis_dir: str = str(Path(__file__).resolve().parents[3])

    update_approval_required: bool = True
    update_window_hour: int = 4
    update_window_minute: int = 0

    model_config = SettingsConfigDict(env_file=".env", env_prefix="NOVA_", extra="ignore")

    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
