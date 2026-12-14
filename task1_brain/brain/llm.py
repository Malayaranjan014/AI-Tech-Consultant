"""Thin wrapper around Claude. Logs tokens, cost and latency for every call.

If there is no API key, the Brain runs in OFFLINE mode so you can still demo and test.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from typing import Any

from .config import Settings
from .db import DB


class LLM:
    def __init__(self, settings: Settings, db: DB):
        self.s, self.db = settings, db
        self._client = None
        if not settings.offline:
            import anthropic
            self._client = anthropic.AsyncAnthropic(api_key=settings.anthropic_key)

    def _cost(self, model: str, tin: int, tout: int) -> float:
        p = self.s.price_fast if model == self.s.fast_model else self.s.price_answer
        return (tin * p[0] + tout * p[1]) / 1_000_000

    async def _call(self, purpose: str, model: str, system: str, content: Any, max_tokens: int) -> str:
        assert self._client is not None
        t0 = time.perf_counter()
        last: Exception | None = None
        for attempt in range(3):  # retry transient errors with backoff
            try:
                r = await self._client.messages.create(
                    model=model, max_tokens=max_tokens, system=system,
                    messages=[{"role": "user", "content": content}])
                break
            except Exception as e:  # noqa: BLE001
                last = e
                await asyncio.sleep(2 ** attempt)
        else:
            raise RuntimeError(f"LLM failed after retries: {last}")
        ms = int((time.perf_counter() - t0) * 1000)
        self.db.log_usage(purpose, model, r.usage.input_tokens, r.usage.output_tokens,
                          self._cost(model, r.usage.input_tokens, r.usage.output_tokens), ms)
        return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")

    async def text(self, purpose: str, system: str, user: str, *, fast: bool = False, max_tokens: int = 900) -> str:
        model = self.s.fast_model if fast else self.s.answer_model
        return await self._call(purpose, model, system, user, max_tokens)

    async def json(self, purpose: str, system: str, user: str, *, fast: bool = False, max_tokens: int = 900) -> dict:
        """Ask for JSON only; parse; retry once if the model wrapped it in prose."""
        for _ in range(2):
            raw = await self.text(purpose, system + "\nReply with ONE JSON object and nothing else.", user,
                                  fast=fast, max_tokens=max_tokens)
            m = re.search(r"\{.*\}", raw, re.S)
            if m:
                try:
                    return json.loads(m.group(0))
                except json.JSONDecodeError:
                    pass
        raise ValueError("model did not return valid JSON")

    async def caption_image(self, data: bytes, media_type: str, context: str) -> str:
        """Multimodal: describe a screenshot so its meaning becomes searchable text."""
        b64 = base64.standard_b64encode(data).decode()
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": b64}},
            {"type": "text", "text": f"This screenshot is from the help article '{context}'. In 2-4 sentences say what it "
                                     "shows: the screen name, every button/label/setting name you can read, and any "
                                     "value that is highlighted. No guessing beyond what is visible."},
        ]
        return await self._call("image_caption", self.s.fast_model,
                                "You describe software screenshots precisely for a search index.", content, 300)
