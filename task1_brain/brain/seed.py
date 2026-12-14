"""Load a few demo articles so everything works with NO internet and NO API key.
Run:  python -m brain.seed"""
import hashlib
import json
from pathlib import Path

from .config import get_settings
from .db import DB
from .parser import chunk_text


def load(db: DB) -> int:
    items = json.loads((Path(__file__).parent.parent / "seed" / "articles.json").read_text())
    for it in items:
        chunks = [(c, "text", None) for c in chunk_text(it["title"], it["text"])]
        db.replace_document(it["url"], it["title"], it.get("breadcrumb", ""),
                            hashlib.sha256(it["text"].encode()).hexdigest(), None, "crawl", chunks)
    return len(items)


if __name__ == "__main__":
    print("seeded", load(DB(get_settings().db_path)), "articles")
