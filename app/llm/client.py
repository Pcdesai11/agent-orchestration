from __future__ import annotations

import json
import re
from typing import Any

from app.config import get_settings

_JSON_BLOCK = re.compile(r"\{.*\}", re.S)


class LLMClient:
    """Small completion facade over OpenAI, Anthropic, or the offline provider."""

    def complete_json(self, role: str, system: str, user: str) -> dict[str, Any]:
        settings = get_settings()
        if settings.resolved_llm_mode() == "fake":
            from app.llm.offline import complete_json

            return complete_json(role, system, user)
        raw = self._complete_live(role, system, user)
        return _parse_json(raw)

    def _complete_live(self, role: str, system: str, user: str) -> str:
        settings = get_settings()
        provider = _provider_for(role, settings)
        if provider == "anthropic":
            from langchain_anthropic import ChatAnthropic

            model = ChatAnthropic(
                model=settings.anthropic_model,
                api_key=settings.anthropic_api_key,
                temperature=0,
            )
        else:
            from langchain_openai import ChatOpenAI

            model = ChatOpenAI(
                model=settings.openai_model,
                api_key=settings.openai_api_key,
                temperature=0,
            )
        message = model.invoke(
            [
                {"role": "system", "content": system + "\n\nReturn only a JSON object."},
                {"role": "user", "content": user},
            ]
        )
        content = message.content
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") if isinstance(part, dict) else str(part) for part in content
            )
        return str(content)


def _provider_for(role: str, settings) -> str:
    # Supervisor and reviewer use Anthropic when that key exists. Specialists
    # prefer OpenAI. Either side falls back to the key that is present.
    prefers_anthropic = role in {"supervisor", "reviewer"}
    if prefers_anthropic and settings.anthropic_api_key:
        return "anthropic"
    if settings.openai_api_key:
        return "openai"
    if settings.anthropic_api_key:
        return "anthropic"
    raise RuntimeError("No model API key is configured")


def _parse_json(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        match = _JSON_BLOCK.search(text)
        if match:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
    raise ValueError(f"Model did not return JSON: {raw[:400]}")


_client: LLMClient | None = None


def get_llm() -> LLMClient:
    global _client
    if _client is None:
        _client = LLMClient()
    return _client
