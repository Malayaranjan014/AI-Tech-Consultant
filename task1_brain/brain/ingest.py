"""The daily sync: compare the sitemap with what we know, touch only what changed."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

from .config import Settings
from .crawler import PoliteFetcher, read_sitemap
from .db import DB
from .llm import LLM
from .parser import ParsedArticle, chunk_text, parse_article

log = logging.getLogger("brain.ingest")
MAX_IMG_BYTES = 4_500_000
IMG_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


@dataclass
class SyncReport:
    added: int = 0
    updated: int = 0
    removed: int = 0
    unchanged: int = 0
    failed: list[str] = field(default_factory=list)
    note: str = ""


class Ingestor:
    def __init__(self, settings: Settings, db: DB, llm: LLM, fetcher: PoliteFetcher | None = None):
        self.s, self.db, self.llm = settings, db, llm
        self.fetcher = fetcher or PoliteFetcher(settings)

    async def _captions(self, art: ParsedArticle) -> list[tuple[str, str, str | None]]:
        """Image -> text. Cached by image URL so a re-crawl of the same screenshot costs nothing."""
        out: list[tuple[str, str, str | None]] = []
        for img_url, alt in art.images[:12]:
            row = self.db.q("SELECT caption FROM images WHERE image_url=?", (img_url,))
            caption = row[0]["caption"] if row else None
            if caption is None and not self.s.offline:
                try:
                    r = await self.fetcher.get(img_url)
                    ctype = r.headers.get("content-type", "").split(";")[0].strip()
                    if r.status_code == 200 and ctype in IMG_TYPES and len(r.content) <= MAX_IMG_BYTES:
                        caption = await self.llm.caption_image(r.content, ctype, art.title)
                        with self.db.tx() as c:
                            c.execute("INSERT OR REPLACE INTO images VALUES(?,?,?)", (img_url, caption, time.time()))
                except Exception as e:  # noqa: BLE001  one bad image must not kill the article
                    log.warning("caption failed %s: %s", img_url, e)
            text = caption or alt
            if text:
                out.append((f"[Screenshot in '{art.title}'] {text}", "image", img_url))
        return out

    async def ingest_url(self, url: str, lastmod: str | None) -> str:
        """Returns 'added' | 'updated' | 'unchanged'."""
        r = await self.fetcher.get(url)
        if r.status_code == 404 or r.status_code == 410:
            self.db.remove_document(url)
            return "removed"
        r.raise_for_status()
        art = parse_article(url, r.text)
        existing = self.db.q("SELECT content_hash FROM documents WHERE url=? AND status='active'", (url,))
        if existing and existing[0]["content_hash"] == art.content_hash:
            return "unchanged"
        chunks = [(c, "text", None) for c in chunk_text(art.title, art.text)] + await self._captions(art)
        self.db.replace_document(url, art.title, art.breadcrumb, art.content_hash, lastmod, "crawl", chunks)
        return "updated" if existing else "added"

    async def sync(self) -> SyncReport:
        rep = SyncReport()
        started = time.time()
        sitemap = await read_sitemap(self.fetcher, self.s.sitemap_url)
        known = self.db.active_docs("crawl")
        # SAFETY: a broken/empty sitemap must never wipe the memory.
        if not sitemap or (known and len(sitemap) < 0.5 * len(known)):
            rep.note = f"sitemap suspicious ({len(sitemap)} urls vs {len(known)} known): removals skipped"
            log.error(rep.note)
            removals: list[str] = []
        else:
            removals = [u for u in known if u not in sitemap]

        todo = [(u, lm) for u, lm in sitemap.items()
                if u not in known or lm is None or known[u]["lastmod"] != lm]
        rep.unchanged = len(sitemap) - len(todo)
        for u in removals:
            self.db.remove_document(u)
            rep.removed += 1

        # Resume support: remember progress per URL
        with self.db.tx() as c:
            c.executemany("INSERT OR IGNORE INTO crawl_state(url,status,attempts,updated_at) VALUES(?, 'pending', 0, ?)",
                          [(u, time.time()) for u, _ in todo])
        for i in range(0, len(todo), self.s.crawl_batch_size):
            batch = todo[i:i + self.s.crawl_batch_size]
            results = await asyncio.gather(*(self._safe(u, lm) for u, lm in batch))
            for (u, _), res in zip(batch, results):
                if res == "added":
                    rep.added += 1
                elif res == "updated":
                    rep.updated += 1
                elif res == "unchanged":
                    rep.unchanged += 1
                elif res == "removed":
                    rep.removed += 1
                else:
                    rep.failed.append(u)
            log.info("batch %d/%d done", i // self.s.crawl_batch_size + 1,
                     -(-len(todo) // self.s.crawl_batch_size))
        with self.db.tx() as c:
            c.execute("INSERT INTO sync_runs(started,finished,added,updated,removed,failed,note) VALUES(?,?,?,?,?,?,?)",
                      (started, time.time(), rep.added, rep.updated, rep.removed, len(rep.failed), rep.note))
        return rep

    async def _safe(self, url: str, lastmod: str | None) -> str:
        try:
            res = await self.ingest_url(url, lastmod)
            with self.db.tx() as c:
                c.execute("UPDATE crawl_state SET status='done', error=NULL, updated_at=? WHERE url=?", (time.time(), url))
            return res
        except Exception as e:  # noqa: BLE001
            with self.db.tx() as c:
                c.execute("UPDATE crawl_state SET status='failed', attempts=attempts+1, error=?, updated_at=? WHERE url=?",
                          (str(e)[:300], time.time(), url))
            return "failed"
