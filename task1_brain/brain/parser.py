"""Turn an article's HTML into clean text, images and chunks."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

from bs4 import BeautifulSoup

MAIN_SELECTORS = ["article", ".article-body", "#article-body", ".article", "main", "#content", "body"]
SKIP_IMG = re.compile(r"(icon|logo|avatar|sprite|spacer|pixel|emoji|badge)", re.I)


@dataclass
class ParsedArticle:
    url: str
    title: str
    breadcrumb: str
    text: str
    images: list[tuple[str, str]] = field(default_factory=list)  # (absolute url, alt text)
    content_hash: str = ""


def parse_article(url: str, html: str) -> ParsedArticle:
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "nav", "footer", "header", "form", "noscript", "aside"]):
        t.decompose()
    h1 = soup.find("h1")
    title = (h1.get_text(" ", strip=True) if h1 else (soup.title.get_text(strip=True) if soup.title else url))
    crumbs = [a.get_text(strip=True) for a in soup.select(".breadcrumb a, .breadcrumbs a, nav[aria-label=breadcrumb] a")]
    main = None
    for sel in MAIN_SELECTORS:
        main = soup.select_one(sel)
        if main and len(main.get_text(strip=True)) > 80:
            break
    main = main or soup
    images: list[tuple[str, str]] = []
    for img in main.find_all("img"):
        src = img.get("src") or img.get("data-src")
        if not src or src.startswith("data:") or SKIP_IMG.search(src):
            continue
        w = img.get("width")
        if w and w.isdigit() and int(w) < 48:
            continue
        images.append((urljoin(url, src), img.get("alt", "").strip()))
    text = re.sub(r"\n{3,}", "\n\n", main.get_text("\n", strip=True))
    h = hashlib.sha256((title + text + "|".join(i for i, _ in images)).encode()).hexdigest()
    return ParsedArticle(url, title, " > ".join(crumbs), text, list(dict.fromkeys(images)), h)


def chunk_text(title: str, text: str, max_chars: int = 900) -> list[str]:
    """Paragraph-aware chunks. Every chunk starts with the article title so it stays findable on its own."""
    paras = [p.strip() for p in text.split("\n") if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        if cur and len(cur) + len(p) > max_chars:
            chunks.append(cur)
            cur = ""
        cur = f"{cur}\n{p}" if cur else p
    if cur:
        chunks.append(cur)
    return [f"{title}\n{c}" for c in chunks] or [title]
