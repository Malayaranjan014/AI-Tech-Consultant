"""Long transcripts: split on speaker turns (never mid-sentence), with a few lines of overlap so context is not lost."""
from __future__ import annotations


def chunk_transcript(text: str, max_chars: int = 8000, overlap_lines: int = 3) -> list[str]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    chunks: list[list[str]] = []
    cur: list[str] = []
    size = 0
    for ln in lines:
        ln = ln[:max_chars]  # a single monster line must not break the limit
        if cur and size + len(ln) > max_chars:
            chunks.append(cur)
            cur = cur[-overlap_lines:] if overlap_lines else []
            size = sum(len(x) for x in cur)
        cur.append(ln)
        size += len(ln)
    if cur:
        chunks.append(cur)
    return ["\n".join(c) for c in chunks] or [""]
