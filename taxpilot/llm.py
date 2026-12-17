"""LLM integration with retries and an offline fallback.

Works with any OpenAI-compatible chat endpoint (Google Gemini, Groq, OpenAI, local Ollama).
Configure with environment variables:
    LLM_API_KEY   – API key (if empty, the agent runs in offline rule-based mode)
    LLM_BASE_URL  – default: Google Gemini's OpenAI-compatible endpoint
    LLM_MODEL     – default: gemini-2.5-flash
"""
from __future__ import annotations

import json
import os
import re
import time

import httpx

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_MODEL = "gemini-2.5-flash"


class LLMUnavailable(Exception):
    pass


class LLMClient:
    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 model: str | None = None, timeout: float = 30.0, retries: int = 2):
        self.api_key = api_key if api_key is not None else os.getenv("LLM_API_KEY", "")
        self.base_url = (base_url or os.getenv("LLM_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or os.getenv("LLM_MODEL") or DEFAULT_MODEL
        self.timeout = timeout
        self.retries = retries

    @property
    def online(self) -> bool:
        return bool(self.api_key)

    def chat(self, system: str, user: str) -> str:
        if not self.online:
            raise LLMUnavailable("No LLM_API_KEY configured")
        last_error = None
        for attempt in range(self.retries + 1):
            try:
                resp = httpx.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={"model": self.model, "temperature": 0,
                          "messages": [{"role": "system", "content": system},
                                       {"role": "user", "content": user}]},
                    timeout=self.timeout,
                )
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise httpx.HTTPStatusError("retryable", request=resp.request, response=resp)
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"]["content"]
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                last_error = exc
                time.sleep(1.5 * (attempt + 1))  # back off, then retry
        raise LLMUnavailable(f"LLM call failed after {self.retries + 1} attempts: {last_error}")

    def chat_json(self, system: str, user: str):
        text = self.chat(system + "\nReply with JSON only.", user)
        match = re.search(r"(\{.*\}|\[.*\])", text, re.S)
        if not match:
            raise LLMUnavailable("LLM reply was not JSON")
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise LLMUnavailable(f"LLM returned invalid JSON: {exc}") from exc
