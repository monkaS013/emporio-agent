"""LLM client configuration: any OpenAI-compatible endpoint, with model fallback."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from openai import APIConnectionError, APIStatusError, OpenAI

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
# First model is the default; the others are tried in order when the provider
# answers 429/5xx (free tiers get overloaded). Override with LLM_MODEL.
DEFAULT_MODELS = ["gemini-3.5-flash-lite", "gemini-3-flash-preview",
                  "gemini-flash-lite-latest", "gemini-3.5-flash"]
RETRYABLE = {429, 500, 502, 503, 504}


@dataclass
class LLMConfig:
    api_key: str
    base_url: str = GEMINI_BASE_URL
    models: list[str] = field(default_factory=lambda: list(DEFAULT_MODELS))
    temperature: float = 0.3

    @classmethod
    def from_env(cls) -> "LLMConfig":
        key = os.getenv("LLM_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not key:
            raise SystemExit(
                "Nenhuma chave de LLM encontrada. Copie .env.example para .env e preencha "
                "GEMINI_API_KEY (grátis em https://aistudio.google.com/apikey)."
            )
        models = [m.strip() for m in os.getenv("LLM_MODEL", "").split(",") if m.strip()]
        return cls(api_key=key, base_url=os.getenv("LLM_BASE_URL", GEMINI_BASE_URL),
                   models=models or list(DEFAULT_MODELS))


class ChatClient:
    """Thin wrapper: one chat.completions call with retry + model fallback."""

    def __init__(self, config: LLMConfig, client: OpenAI | None = None):
        self.config = config
        # Retries are handled here (model fallback), so the SDK's own are off;
        # worst case is bounded at ~len(models) * 3 rounds * timeout.
        self.client = client or OpenAI(api_key=config.api_key, base_url=config.base_url,
                                       timeout=30, max_retries=0)
        self.last_model: str | None = None
        self.backoff = [2, 8, 20]  # seconds slept after each failed round

    def complete(self, messages: list[dict], tools: list[dict]):
        last_error: Exception | None = None
        # Free tiers return 503 "high demand" in bursts: go through the model
        # list a few times with growing pauses before giving up.
        for round_, pause in enumerate(self.backoff):
            for model in self.config.models:
                try:
                    resp = self.client.chat.completions.create(
                        model=model, messages=messages, tools=tools,
                        temperature=self.config.temperature,
                    )
                    self.last_model = model
                    return resp.choices[0].message
                except APIStatusError as exc:
                    last_error = exc
                    if exc.status_code not in RETRYABLE:
                        raise
                except APIConnectionError as exc:
                    last_error = exc
            if round_ < len(self.backoff) - 1:
                time.sleep(pause)
        raise RuntimeError(f"Todos os modelos falharam: {last_error}")
