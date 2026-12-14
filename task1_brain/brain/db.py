"""SQLite storage. FTS5 gives us BM25 keyword search with zero extra services.

Tables
  documents   one row per article (or expert answer / custom doc)
  chunks_fts  searchable text pieces (text chunks AND image captions)
  images      cache of image captions so we never caption the same picture twice
  crawl_state per-URL progress, so a crashed first crawl can resume
  tasks       questions the bot could not answer -> human expert queue
  usage       every LLM call: model, tokens, cost (feeds EVALS.md)
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(
  url TEXT PRIMARY KEY, title TEXT, breadcrumb TEXT, content_hash TEXT, lastmod TEXT,
  source TEXT NOT NULL DEFAULT 'crawl',          -- crawl | expert | custom
  status TEXT NOT NULL DEFAULT 'active',         -- active | removed
  updated_at REAL
);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  text, url UNINDEXED, kind UNINDEXED, image_url UNINDEXED, tokenize='porter unicode61'
);
CREATE TABLE IF NOT EXISTS images(
  image_url TEXT PRIMARY KEY, caption TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS crawl_state(
  url TEXT PRIMARY KEY, status TEXT, attempts INTEGER DEFAULT 0, error TEXT, updated_at REAL
);
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT, norm TEXT, status TEXT DEFAULT 'open',
  answer TEXT, answered_by TEXT, created_at REAL, answered_at REAL
);
CREATE TABLE IF NOT EXISTS usage(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, purpose TEXT, model TEXT,
  in_tokens INTEGER, out_tokens INTEGER, cost_usd REAL, latency_ms INTEGER
);
CREATE TABLE IF NOT EXISTS sync_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, started REAL, finished REAL,
  added INTEGER, updated INTEGER, removed INTEGER, failed INTEGER, note TEXT
);
"""


class DB:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self.conn
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        return self.conn.execute(sql, args).fetchall()

    # ---- documents -------------------------------------------------------
    def replace_document(self, url: str, title: str, breadcrumb: str, content_hash: str,
                         lastmod: str | None, source: str, chunks: list[tuple[str, str, str | None]]) -> None:
        """Atomically swap an article's old chunks for new ones. chunks = (text, kind, image_url)."""
        with self.tx() as c:
            c.execute("DELETE FROM chunks_fts WHERE url=?", (url,))
            c.execute(
                """INSERT INTO documents(url,title,breadcrumb,content_hash,lastmod,source,status,updated_at)
                   VALUES(?,?,?,?,?,?, 'active', ?)
                   ON CONFLICT(url) DO UPDATE SET title=excluded.title, breadcrumb=excluded.breadcrumb,
                   content_hash=excluded.content_hash, lastmod=excluded.lastmod, source=excluded.source,
                   status='active', updated_at=excluded.updated_at""",
                (url, title, breadcrumb, content_hash, lastmod, source, time.time()))
            c.executemany("INSERT INTO chunks_fts(text,url,kind,image_url) VALUES(?,?,?,?)",
                          [(t, url, k, i) for t, k, i in chunks])

    def remove_document(self, url: str) -> None:
        """A removed article must never appear in answers: drop its chunks, keep a tombstone row."""
        with self.tx() as c:
            c.execute("DELETE FROM chunks_fts WHERE url=?", (url,))
            c.execute("UPDATE documents SET status='removed', updated_at=? WHERE url=?", (time.time(), url))

    def active_docs(self, source: str | None = None) -> dict[str, sqlite3.Row]:
        sql = "SELECT * FROM documents WHERE status='active'"
        args: tuple = ()
        if source:
            sql += " AND source=?"
            args = (source,)
        return {r["url"]: r for r in self.q(sql, args)}

    def log_usage(self, purpose: str, model: str, tin: int, tout: int, cost: float, ms: int) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO usage(ts,purpose,model,in_tokens,out_tokens,cost_usd,latency_ms) VALUES(?,?,?,?,?,?,?)",
                      (time.time(), purpose, model, tin, tout, cost, ms))
