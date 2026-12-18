"""Embedding backends. Live mode uses OpenAI when a key is present.

The offline embedder is a hashed bag of tokens. It is stable across runs and
does not download a model, so demos and tests can use Chroma without network
access. It is not a substitute for a semantic model.
"""

from __future__ import annotations

import hashlib
import math
import re

from app.config import get_settings

_TOKEN = re.compile(r"[a-z0-9]+")
_DIM = 64


class HashingEmbedder:
    def __call__(self, input: list[str]) -> list[list[float]]:
        return [self.embed(text) for text in input]

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * _DIM
        tokens = _TOKEN.findall(text.lower())
        if not tokens:
            return vector
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:2], "little") % _DIM
            sign = 1.0 if digest[2] % 2 == 0 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]


class OpenAIEmbedder:
    def __init__(self, api_key: str) -> None:
        from openai import OpenAI

        self._client = OpenAI(api_key=api_key)

    def __call__(self, input: list[str]) -> list[list[float]]:
        response = self._client.embeddings.create(model="text-embedding-3-small", input=input)
        return [item.embedding for item in response.data]


def build_embedder():
    settings = get_settings()
    if settings.resolved_llm_mode() == "live" and settings.openai_api_key:
        return OpenAIEmbedder(settings.openai_api_key)
    return HashingEmbedder()
