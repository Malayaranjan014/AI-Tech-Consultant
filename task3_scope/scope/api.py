"""API + approval gate. Nothing reaches the client until a human approves."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from .brain_client import BrainClient
from .config import Settings
from .llm import ClaudeLLM
from .pipeline import Ctx, build_initial, update_from_followup
from .store import Store


class NewProject(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    client: str = Field(default="", max_length=120)


class TranscriptIn(BaseModel):
    title: str = Field(default="Meeting", max_length=120)
    text: str = Field(min_length=20, max_length=500_000)


class ApproveIn(BaseModel):
    approved_by: str = Field(min_length=2, max_length=80)
    acknowledge_blockers: bool = False


class RejectIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


def create_app(ctx: Ctx | None = None, store: Store | None = None) -> FastAPI:
    s = Settings()
    store = store or Store(s.data_dir)
    holder: dict = {"ctx": ctx}

    def get_ctx() -> Ctx:
        if holder["ctx"] is None:
            try:
                holder["ctx"] = Ctx(ClaudeLLM(s), BrainClient(s), s)
            except RuntimeError as e:
                raise HTTPException(503, str(e))
        return holder["ctx"]

    app = FastAPI(title="Meeting to Scope of Work", version="1.0")

    def project(pid: str):
        try:
            return store.get(pid)
        except KeyError:
            raise HTTPException(404, "project not found")

    def version(pid: str, v: int):
        p = project(pid)
        if not 1 <= v <= len(p.versions):
            raise HTTPException(404, "version not found")
        return p, p.versions[v - 1]

    @app.get("/")
    def home() -> FileResponse:
        return FileResponse(Path(__file__).parent.parent / "static" / "index.html")

    @app.get("/api/projects")
    def list_projects() -> list[dict]:
        return [{"id": p.id, "name": p.name, "client": p.client, "versions": len(p.versions)} for p in store.all()]

    @app.post("/api/projects")
    def new_project(b: NewProject) -> dict:
        p = store.create(b.name, b.client)
        return {"id": p.id}

    @app.get("/api/projects/{pid}")
    def get_project(pid: str):
        return project(pid)

    @app.post("/api/projects/{pid}/transcripts")
    async def add_transcript(pid: str, b: TranscriptIn):
        """1st transcript -> version 1. Later transcripts -> a NEW version that updates the last one (not a restart)."""
        p = project(pid)
        c = get_ctx()
        before = getattr(c.llm, "cost_usd", 0.0)
        try:
            sc = await (build_initial(c, p, b.title, b.text) if not p.versions else update_from_followup(c, p, b.title, b.text))
        except (RuntimeError, ValueError) as e:  # LLM down or invalid output after retries: fail loudly, change nothing
            raise HTTPException(502, f"agents failed: {e}")
        sc.cost_usd = round(getattr(c.llm, "cost_usd", 0.0) - before, 4)
        p.versions.append(sc)
        store.save(p)
        return sc

    @app.get("/api/projects/{pid}/versions/{v}")
    def get_version(pid: str, v: int):
        return version(pid, v)[1]

    @app.post("/api/projects/{pid}/versions/{v}/approve")
    def approve(pid: str, v: int, b: ApproveIn):
        p, sc = version(pid, v)
        if sc.status != "in_review":
            raise HTTPException(409, f"version is '{sc.status}', only 'in_review' can be approved")
        blockers = [n for n in sc.review_notes if n.get("severity") == "blocker"]
        if blockers and not b.acknowledge_blockers:
            raise HTTPException(409, {"error": "review has blockers", "blockers": blockers})
        sc.status, sc.approved_by = "approved", b.approved_by
        store.save(p)
        return {"status": "approved"}

    @app.post("/api/projects/{pid}/versions/{v}/reject")
    def reject(pid: str, v: int, b: RejectIn):
        p, sc = version(pid, v)
        if sc.status == "approved":
            raise HTTPException(409, "already approved")
        sc.status = "rejected"
        sc.review_notes.append({"severity": "info", "text": f"Rejected by human: {b.reason}"})
        store.save(p)
        return {"status": "rejected"}

    @app.get("/api/projects/{pid}/versions/{v}/export", response_class=PlainTextResponse)
    def export(pid: str, v: int, doc: str = "proposal") -> str:
        _, sc = version(pid, v)
        if sc.status != "approved":
            raise HTTPException(409, "Not approved: a human must approve this version before anything is exported")
        return sc.proposal_md if doc == "proposal" else sc.scope_md

    return app


