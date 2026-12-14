"""HTTP API. Tasks 2 and 3 call this. Interactive docs are auto-generated at /docs (OpenAPI)."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .answer import ask
from .config import get_settings
from .db import DB
from .ingest import Ingestor
from .llm import LLM
from .retrieve import search
from .tasks import add_custom_document, answer_task

logging.basicConfig(level=logging.INFO)
S = get_settings()
db = DB(S.db_path)
llm = LLM(S, db)
ingestor = Ingestor(S, db, llm)
state: dict = {"syncing": False, "last_report": None}


async def run_sync() -> None:
    if state["syncing"]:
        return
    state["syncing"] = True
    try:
        state["last_report"] = (await ingestor.sync()).__dict__
    except Exception as e:  # noqa: BLE001
        state["last_report"] = {"error": str(e)}
    finally:
        state["syncing"] = False


async def _daily_loop() -> None:
    while True:
        await run_sync()
        await asyncio.sleep(S.sync_every_hours * 3600)


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(_daily_loop()) if S.sync_on_schedule else None
    yield
    if task:
        task.cancel()


def auth(x_api_key: str | None = Header(default=None)) -> None:
    if S.api_key and x_api_key != S.api_key:
        raise HTTPException(401, "bad or missing X-API-Key")


app = FastAPI(title="Knowledge Brain API", version="1.0",
              description="Ask questions, search, and teach the Brain. Used by the Inbox Agent and Scope agents.",
              lifespan=lifespan)


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    top_k: int = Field(6, ge=1, le=12)
    create_task_if_unknown: bool = True


class SearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    top_k: int = Field(6, ge=1, le=20)


class ExpertAnswerIn(BaseModel):
    answer: str = Field(min_length=3, max_length=5000)
    expert: str = "expert"


class DocIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    text: str = Field(min_length=10, max_length=100_000)
    doc_id: str | None = None


@app.get("/health")
def health() -> dict:
    return {"ok": True, "offline_mode": S.offline, "models": {"fast": S.fast_model, "answer": S.answer_model}}


@app.post("/v1/ask", dependencies=[Depends(auth)])
async def v1_ask(body: AskIn) -> dict:
    a = await ask(db, llm, body.question, body.top_k, body.create_task_if_unknown)
    return a.__dict__


@app.post("/v1/search", dependencies=[Depends(auth)])
def v1_search(body: SearchIn) -> dict:
    return {"results": [h.__dict__ for h in search(db, body.query, body.top_k)]}


@app.post("/v1/sync", dependencies=[Depends(auth)], status_code=202)
async def v1_sync(bg: BackgroundTasks) -> dict:
    if state["syncing"]:
        return {"status": "already running"}
    bg.add_task(run_sync)
    return {"status": "started"}


@app.get("/v1/sync/status", dependencies=[Depends(auth)])
def v1_sync_status() -> dict:
    return {"syncing": state["syncing"], "last_report": state["last_report"],
            "runs": [dict(r) for r in db.q("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 5")]}


@app.get("/v1/tasks", dependencies=[Depends(auth)])
def v1_tasks(status: str = "open") -> dict:
    return {"tasks": [dict(r) for r in db.q("SELECT id,question,status,answer,created_at FROM tasks WHERE status=? ORDER BY id DESC", (status,))]}


@app.post("/v1/tasks/{task_id}/answer", dependencies=[Depends(auth)])
def v1_task_answer(task_id: int, body: ExpertAnswerIn) -> dict:
    try:
        return {"stored_as": answer_task(db, task_id, body.answer, body.expert)}
    except KeyError:
        raise HTTPException(404, "task not found")


@app.post("/v1/documents", dependencies=[Depends(auth)])
def v1_add_doc(body: DocIn) -> dict:
    return {"stored_as": add_custom_document(db, body.title, body.text, body.doc_id)}


@app.get("/v1/stats", dependencies=[Depends(auth)])
def v1_stats() -> dict:
    one = lambda sql: db.q(sql)[0][0]  # noqa: E731
    return {
        "articles": one("SELECT COUNT(*) FROM documents WHERE status='active'"),
        "removed": one("SELECT COUNT(*) FROM documents WHERE status='removed'"),
        "image_captions": one("SELECT COUNT(*) FROM images"),
        "open_tasks": one("SELECT COUNT(*) FROM tasks WHERE status='open'"),
        "llm_cost_usd": round(one("SELECT COALESCE(SUM(cost_usd),0) FROM usage"), 4),
    }


@app.get("/")
def home() -> FileResponse:
    return FileResponse(Path(__file__).parent.parent / "static" / "index.html")
