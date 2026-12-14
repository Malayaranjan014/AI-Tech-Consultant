import httpx
import pytest

from brain.answer import ask
from brain.crawler import PoliteFetcher, parse_sitemap_xml
from brain.ingest import Ingestor
from brain.parser import chunk_text, parse_article
from brain.retrieve import search
from brain.tasks import add_custom_document, answer_task

ARTICLE = "<html><body><nav>MENU</nav><article><h1>{t}</h1><p>{b}</p><p>Click the Save button on the settings page to keep your changes and refresh the cache.</p><img src='/img/shot.png' alt='Settings screen'><img src='/icon-x.png'></article></body></html>"


def sitemap(urls: dict[str, str]) -> str:
    items = "".join(f"<url><loc>{u}</loc><lastmod>{lm}</lastmod></url>" for u, lm in urls.items())
    return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{items}</urlset>'


def make_ingestor(env, pages: dict, smap: dict):
    s, db, llm = env

    def handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        if u.endswith("robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if u.endswith("sitemap.xml"):
            return httpx.Response(200, text=sitemap(smap["urls"]))
        if u in pages:
            return httpx.Response(200, text=pages[u])
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    from dataclasses import replace
    s2 = replace(s, sitemap_url="https://h.test/sitemap.xml")
    return Ingestor(s2, db, llm, PoliteFetcher(s2, client)), db, llm


def test_sitemap_parse():
    kids, pages = parse_sitemap_xml(sitemap({"https://h.test/a": "2026-01-01"}))
    assert pages == {"https://h.test/a": "2026-01-01"} and kids == []


def test_parser_strips_nav_and_icons():
    a = parse_article("https://h.test/a", ARTICLE.format(t="Refund rules", b="Refunds take 5 days."))
    assert a.title == "Refund rules" and "MENU" not in a.text
    assert [u for u, _ in a.images] == ["https://h.test/img/shot.png"]


def test_chunks_carry_title():
    assert all(c.startswith("T\n") for c in chunk_text("T", "p1\n" * 200))


async def test_full_lifecycle_add_update_remove(env):
    smap = {"urls": {"https://h.test/a": "1", "https://h.test/b": "1"}}
    pages = {"https://h.test/a": ARTICLE.format(t="Alpha", b="Alpha explains quantum widgets in detail here."),
             "https://h.test/b": ARTICLE.format(t="Beta", b="Beta explains refund handling in detail here.")}
    ing, db, llm = make_ingestor(env, pages, smap)

    r = await ing.sync()
    assert (r.added, r.updated, r.removed) == (2, 0, 0)
    assert search(db, "quantum widgets")[0].title == "Alpha"

    # nothing changed: nothing is re-fetched or re-written
    r = await ing.sync()
    assert (r.added, r.updated, r.removed) == (0, 0, 0)

    # page A changes, page B disappears from the sitemap (and we add a 3rd page so the 50% safety rule passes)
    pages["https://h.test/a"] = ARTICLE.format(t="Alpha", b="Alpha now explains hyperspace teleporters instead.")
    pages["https://h.test/c"] = ARTICLE.format(t="Gamma", b="Gamma explains billing invoices in detail here.")
    smap["urls"] = {"https://h.test/a": "2", "https://h.test/c": "1"}
    r = await ing.sync()
    assert (r.added, r.updated, r.removed) == (1, 1, 1)
    assert search(db, "hyperspace teleporters")
    assert not search(db, "quantum widgets")           # old text is gone
    assert not search(db, "refund handling")           # removed article never answers


async def test_empty_sitemap_never_wipes_memory(env):
    smap = {"urls": {"https://h.test/a": "1"}}
    pages = {"https://h.test/a": ARTICLE.format(t="Alpha", b="Alpha explains quantum widgets in detail here.")}
    ing, db, _ = make_ingestor(env, pages, smap)
    await ing.sync()
    smap["urls"] = {}
    r = await ing.sync()
    assert r.removed == 0 and "suspicious" in r.note
    assert search(db, "quantum widgets")


async def test_failed_page_is_recorded_not_fatal(env):
    smap = {"urls": {"https://h.test/a": "1", "https://h.test/missing": "1"}}
    pages = {"https://h.test/a": ARTICLE.format(t="Alpha", b="Alpha explains quantum widgets in detail here.")}
    ing, db, _ = make_ingestor(env, pages, smap)
    r = await ing.sync()
    assert r.added == 1 and r.removed == 1 and not r.failed  # a 404 page is treated as gone, never crashes the run


async def test_unknown_question_creates_task_and_expert_answer_flows_back(env):
    _, db, llm = env
    add_custom_document(db, "Shipping", "We ship worldwide in 3 days.")
    a = await ask(db, llm, "Do you support quantum teleportation billing?")
    assert not a.answerable and a.task_id
    # duplicate question does not create a 2nd task
    assert (await ask(db, llm, "quantum teleportation billing support do you?")).task_id == a.task_id
    answer_task(db, a.task_id, "Yes, enable Quantum Billing under Admin > Labs.")
    b = await ask(db, llm, "Do you support quantum teleportation billing?")
    assert b.answerable and b.sources[0]["expert"] is True


def test_api_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("BRAIN_DB", str(tmp_path / "api.sqlite"))
    from fastapi.testclient import TestClient
    import importlib
    import brain.api as api
    importlib.reload(api)
    from brain.seed import load
    load(api.db)
    c = TestClient(api.app)
    r = c.post("/v1/ask", json={"question": "How do refunds work?"}).json()
    assert r["answerable"] and r["sources"]
    assert c.post("/v1/ask", json={"question": "xyzzy plugh frobnicate"}).json()["task_id"]
    assert c.get("/v1/stats").json()["articles"] == 4
    assert c.post("/v1/ask", json={"question": "a"}).status_code == 422
