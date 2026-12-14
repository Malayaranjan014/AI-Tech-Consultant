"""Polite fetching. The first full crawl must not hurt the help center's server.

Rules we follow:
  * obey robots.txt
  * at most N requests in flight (default 2) AND at least X seconds between requests (default 1s)
  * honour Retry-After on 429/503, exponential backoff on other errors
  * every URL's progress is saved (crawl_state) so a crash resumes instead of restarting
"""
from __future__ import annotations

import asyncio
import time
import xml.etree.ElementTree as ET
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from .config import Settings


class PoliteFetcher:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.s = settings
        self.client = client or httpx.AsyncClient(
            headers={"User-Agent": settings.user_agent}, timeout=30, follow_redirects=True)
        self._sem = asyncio.Semaphore(settings.crawl_concurrency)
        self._lock = asyncio.Lock()
        self._last = 0.0
        self._robots: dict[str, RobotFileParser | None] = {}

    async def _wait_turn(self) -> None:
        async with self._lock:
            gap = self.s.crawl_min_delay - (time.monotonic() - self._last)
            if gap > 0:
                await asyncio.sleep(gap)
            self._last = time.monotonic()

    async def allowed(self, url: str) -> bool:
        host = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
        if host not in self._robots:
            rp = RobotFileParser()
            try:
                r = await self.client.get(host + "/robots.txt")
                rp.parse(r.text.splitlines()) if r.status_code == 200 else rp.parse([])
                self._robots[host] = rp
            except httpx.HTTPError:
                self._robots[host] = None  # robots unreachable: be conservative but do not block forever
        rp = self._robots[host]
        return True if rp is None else rp.can_fetch(self.s.user_agent, url)

    async def get(self, url: str, *, retries: int = 4) -> httpx.Response:
        if not await self.allowed(url):
            raise PermissionError(f"robots.txt disallows {url}")
        async with self._sem:
            for attempt in range(retries):
                await self._wait_turn()
                try:
                    r = await self.client.get(url)
                except httpx.HTTPError:
                    await asyncio.sleep(2 ** attempt)
                    continue
                if r.status_code in (429, 503):
                    wait = float(r.headers.get("Retry-After", 2 ** (attempt + 1)))
                    await asyncio.sleep(min(wait, 60))
                    continue
                if r.status_code >= 500:
                    await asyncio.sleep(2 ** attempt)
                    continue
                return r
        raise RuntimeError(f"gave up on {url}")

    async def close(self) -> None:
        await self.client.aclose()


def parse_sitemap_xml(xml_text: str) -> tuple[list[str], dict[str, str | None]]:
    """Returns (child_sitemaps, {page_url: lastmod}). Handles sitemap indexes."""
    root = ET.fromstring(xml_text.encode())
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    kids = [e.findtext("s:loc", namespaces=ns, default="").strip() for e in root.findall("s:sitemap", ns)]
    pages: dict[str, str | None] = {}
    for u in root.findall("s:url", ns):
        loc = u.findtext("s:loc", namespaces=ns, default="").strip()
        if loc:
            pages[loc] = (u.findtext("s:lastmod", namespaces=ns) or None)
    return [k for k in kids if k], pages


async def read_sitemap(fetcher: PoliteFetcher, url: str, depth: int = 0) -> dict[str, str | None]:
    r = await fetcher.get(url)
    r.raise_for_status()
    kids, pages = parse_sitemap_xml(r.text)
    if depth < 3:
        for k in kids:
            pages.update(await read_sitemap(fetcher, k, depth + 1))
    return pages
