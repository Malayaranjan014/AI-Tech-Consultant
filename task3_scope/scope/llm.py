from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from .config import Settings

T = TypeVar("T", bound=BaseModel)


class LLMLike(Protocol):
    cost_usd: float
    async def json(self, purpose: str, system: str, user: str, schema: type[T], *, fast: bool = False) -> T: ...
    async def text(self, purpose: str, system: str, user: str, *, fast: bool = False) -> str: ...


class ClaudeLLM:
    def __init__(self, s: Settings):
        if not s.key:
            raise RuntimeError("Task 3 needs ANTHROPIC_API_KEY (copy .env.example to .env)")
        import anthropic
        self.s, self.c = s, anthropic.AsyncAnthropic(api_key=s.key)
        self.cost_usd = 0.0
        self.log: list[dict] = []   # purpose, model, tokens, usd, ms  -> EVALS.md

    async def _call(self, purpose: str, system: str, user: str, fast: bool, max_tokens: int) -> str:
        model = self.s.fast if fast else self.s.smart
        price = self.s.price_fast if fast else self.s.price_smart
        err: Exception | None = None
        for i in range(3):
            t0 = time.perf_counter()
            try:
                r = await self.c.messages.create(model=model, max_tokens=max_tokens, system=system,
                                                 messages=[{"role": "user", "content": user}])
                usd = (r.usage.input_tokens * price[0] + r.usage.output_tokens * price[1]) / 1e6
                self.cost_usd += usd
                self.log.append({"purpose": purpose, "model": model, "in": r.usage.input_tokens,
                                 "out": r.usage.output_tokens, "usd": usd, "ms": int((time.perf_counter() - t0) * 1000)})
                return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
            except Exception as e:  # noqa: BLE001
                err = e
                await asyncio.sleep(2 ** i)
        raise RuntimeError(f"{purpose}: LLM failed after retries: {err}")

    async def text(self, purpose: str, system: str, user: str, *, fast: bool = False) -> str:
        return await self._call(purpose, system, user, fast, 2500)

    async def json(self, purpose: str, system: str, user: str, schema: type[T], *, fast: bool = False) -> T:
        """Schema-validated output. On invalid output the error is fed back once or twice (self-repair)."""
        hint = f"\nReply with ONE JSON object matching this JSON schema, nothing else:\n{json.dumps(schema.model_json_schema())[:3000]}"
        prompt, last = user, ""
        for _ in range(3):
            raw = await self._call(purpose, system + hint, prompt, fast, 3000)
            m = re.search(r"\{.*\}", raw, re.S)
            try:
                return schema.model_validate_json(m.group(0) if m else raw)
            except (ValidationError, ValueError) as e:
                last = str(e)[:300]
                prompt = f"{user}\n\nYour previous reply was invalid: {last}\nReturn corrected JSON only."
        raise ValueError(f"{purpose}: no valid JSON after 3 tries ({last})")
