"""Human-in-the-loop. Unanswered question -> task -> expert answer -> becomes searchable memory."""
from __future__ import annotations

import hashlib
import re
import time

from .db import DB
from .parser import chunk_text


def _norm(q: str) -> str:
    return " ".join(sorted(set(re.findall(r"[a-z0-9]+", q.lower()))))


def create_task(db: DB, question: str) -> int:
    n = _norm(question)
    old = db.q("SELECT id FROM tasks WHERE norm=? AND status='open'", (n,))
    if old:
        return old[0]["id"]  # do not spam experts with duplicates
    with db.tx() as c:
        cur = c.execute("INSERT INTO tasks(question,norm,created_at) VALUES(?,?,?)", (question, n, time.time()))
        return int(cur.lastrowid)


def answer_task(db: DB, task_id: int, answer: str, expert: str = "expert") -> str:
    rows = db.q("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not rows:
        raise KeyError(task_id)
    t = rows[0]
    with db.tx() as c:
        c.execute("UPDATE tasks SET status='answered', answer=?, answered_by=?, answered_at=? WHERE id=?",
                  (answer, expert, time.time(), task_id))
    url = f"expert://task/{task_id}"
    body = f"Question: {t['question']}\nExpert answer: {answer}"
    db.replace_document(url, t["question"], "Expert answers", hashlib.sha256(body.encode()).hexdigest(), None,
                        "expert", [(c, "text", None) for c in chunk_text(t["question"], body)])
    return url


def add_custom_document(db: DB, title: str, text: str, doc_id: str | None = None) -> str:
    """Custom knowledge base: any business can paste its own docs (policies, refund rules...)."""
    url = f"custom://{doc_id or hashlib.sha1(title.encode()).hexdigest()[:10]}"
    db.replace_document(url, title, "Custom", hashlib.sha256(text.encode()).hexdigest(), None, "custom",
                        [(c, "text", None) for c in chunk_text(title, text)])
    return url
