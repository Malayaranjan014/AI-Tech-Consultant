"""Calls Task 1 over HTTP only (never imports its code)."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import httpx

from .config import Settings


@dataclass
class BrainAnswer:
    available: bool
    answerable: bool = False
    answer: str = ""
    sources: list[str] = field(default_factory=list)


class BrainClient:
    def __init__(self, s: Settings, client: httpx.AsyncClient | None = None):
        self.s = s
        self.c = client or httpx.AsyncClient(timeout=30)

    async def ask(self, question: str) -> BrainAnswer:
        h = {"x-api-key": self.s.brain_key} if self.s.brain_key else {}
        for i in range(3):
            try:
                # create_task_if_unknown=False: scoping must not spam the experts' queue
                r = await self.c.post(f"{self.s.brain_url}/v1/ask", headers=h,
                                      json={"question": question, "create_task_if_unknown": False})
                r.raise_for_status()
                j = r.json()
                return BrainAnswer(True, j["answerable"], j["answer"], [x["url"] for x in j.get("sources", [])])
            except (httpx.HTTPError, KeyError, ValueError):
                await asyncio.sleep(0.5 * 2 ** i)
        return BrainAnswer(available=False)
