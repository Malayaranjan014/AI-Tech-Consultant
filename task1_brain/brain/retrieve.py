"""Keyword retrieval with BM25 (SQLite FTS5). No vector DB needed for a help center this size.
Swap in embeddings later: only `search()` has to change."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .db import DB

STOP = set("""a an the is are was were be been to of in on for and or but if how do does did can could should would i my me
we our you your it its this that these those what when where why which who with from at by as not no yes there their
about into over after before""".split())


@dataclass
class Hit:
    id: int
    url: str
    title: str
    text: str
    kind: str
    image_url: str | None
    score: float  # higher is better


def _terms(q: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", q.lower()) if w not in STOP and len(w) > 1]


def search(db: DB, query: str, k: int = 6) -> list[Hit]:
    terms = _terms(query)
    if not terms:
        return []
    match = " OR ".join(f'"{t}"' for t in dict.fromkeys(terms))
    rows = db.q(
        """SELECT f.rowid AS id, f.url, f.text, f.kind, f.image_url, d.title, bm25(chunks_fts) AS s
           FROM chunks_fts f JOIN documents d ON d.url=f.url AND d.status='active'
           WHERE chunks_fts MATCH ? ORDER BY s LIMIT ?""", (match, k))
    return [Hit(r["id"], r["url"], r["title"], r["text"], r["kind"], r["image_url"], -r["s"]) for r in rows]
