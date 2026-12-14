import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from scope.agents import FeasOut, EstOut, NoteOut, QOut, ReconOut, ReqList
from scope.api import create_app
from scope.brain_client import BrainClient
from scope.chunking import chunk_transcript
from scope.config import Settings
from scope.models import Project, Task
from scope.pipeline import Ctx, build_initial, update_from_followup
from scope.store import Store

S = Settings(key="x", rate=50, contingency=0.15)


class ScriptedLLM:
    """Stands in for Claude: returns valid, canned JSON per agent so we can test the pipeline logic deterministically."""
    def __init__(self, extract_by_marker: dict[str, list[dict]]):
        self.cost_usd, self.calls, self.markers = 0.0, [], extract_by_marker

    async def json(self, purpose, system, user, schema, *, fast=False):
        self.calls.append(purpose)
        if purpose == "extract_map":
            for marker, reqs in self.markers.items():
                if marker in user:
                    return schema.model_validate({"requirements": reqs})
            return schema.model_validate({"requirements": []})
        if purpose == "extract_reduce":
            return schema.model_validate({"requirements": json.loads(user)[:3]})
        if purpose == "reconcile":
            ex = json.loads(user)["existing"]
            ids = {e["title"]: e["id"] for e in ex}
            return schema.model_validate({"items": [
                {"action": "changed", "matches_id": ids["Better search"], "title": "Better search", "description": "Sort by distance with a 10 mile radius filter", "vague": False},
                {"action": "removed", "matches_id": ids["New logo"], "title": "New logo", "description": "dropped"},
                {"action": "new", "matches_id": None, "title": "Monthly card payments", "description": "Members pay monthly by card, email receipt", "priority": "must"},
                {"action": "unchanged", "matches_id": ids["Photo contact form"], "title": "Photo contact form", "description": "same"},
            ]})
        if purpose == "clarify":
            vague = [r for r in json.loads(user) if r["vague"]]
            return schema.model_validate({"questions": [{"requirement_id": r["id"], "question": f"What does better mean for {r['title']}?"} for r in vague]})
        if purpose == "feasibility":
            return schema.model_validate({"approach": "existing_setting" if "Search Settings" in user else "custom", "note": "Admin > Settings > Search Settings"})
        if purpose == "estimate":
            cfg = "APPROACH: existing_setting" in user
            h = 1.0 if cfg else 8.0
            return schema.model_validate({"tasks": [{"title": "do it", "role": "dev", "hours_min": h * 0.5, "hours_likely": h, "hours_max": h * 2}]})
        if purpose == "review":
            return schema.model_validate({"notes": [{"severity": "info", "text": "Add a testing line item"}]})
        raise AssertionError(purpose)

    async def text(self, purpose, system, user, *, fast=False):
        self.calls.append(purpose)
        return f"# {purpose}\nNarrative text."


def brain(down: bool = False) -> BrainClient:
    def h(req: httpx.Request) -> httpx.Response:
        if down:
            raise httpx.ConnectError("down")
        q = json.loads(req.content)["question"]
        if "search" in q.lower():
            return httpx.Response(200, json={"answerable": True, "answer": "Use Admin > Settings > Search Settings to sort results.", "sources": [{"url": "https://kb/search"}]})
        return httpx.Response(200, json={"answerable": False, "answer": "", "sources": []})
    return BrainClient(S, httpx.AsyncClient(transport=httpx.MockTransport(h)))


M1 = [{"title": "Better search", "description": "Search should be better", "vague": True, "priority": "must"},
      {"title": "Photo contact form", "description": "Form with photo upload"},
      {"title": "New logo", "description": "Swap header logo"}]


def ctx(down=False):
    return Ctx(ScriptedLLM({"CLIENT:": M1}), brain(down), S)


def test_chunking_covers_every_line_and_respects_limit():
    text = "\n".join(f"SPEAKER: line number {i} " + "x" * 50 for i in range(500))
    chunks = chunk_transcript(text, 2000, 3)
    assert len(chunks) > 5 and all(len(c) < 2200 for c in chunks)
    joined = "\n".join(chunks)
    assert all(f"line number {i} " in joined for i in range(500))


def test_task_hours_must_be_ordered():
    with pytest.raises(ValidationError):
        Task(title="x", hours_min=5, hours_likely=2, hours_max=9)


async def test_initial_scope_uses_existing_settings_and_asks_questions():
    c = ctx()
    p = Project(id="p", name="Plumbers")
    v1 = await build_initial(c, p, "Kickoff", "CLIENT: search is bad")
    assert [r.id for r in v1.active()] == ["R1", "R2", "R3"]
    f = {x.requirement_id: x for x in v1.feasibility}
    assert f["R1"].approach == "existing_setting" and f["R1"].sources
    assert f["R2"].approach == "custom"
    assert v1.hours_for("R1") == 1 and v1.hours_for("R2") == 8      # a setting costs far less than custom code
    assert any(t.is_config for t in v1.tasks if t.requirement_id == "R1")
    assert [q.requirement_id for q in v1.questions] == ["R1"]       # only the vague one
    assert v1.status == "in_review"                                  # never auto-approved
    assert "| **Total**" in v1.proposal_md and "Narrative text." in v1.proposal_md
    assert round(v1.total_hours(0.15), 1) == round((1 + 8 + 8) * 1.15, 1)


async def test_long_transcript_is_mapped_in_chunks_then_merged():
    c = ctx()
    long = "\n".join(f"CLIENT: sentence {i} " + "y" * 200 for i in range(300))
    await build_initial(c, Project(id="p", name="x"), "Long", long)
    assert c.llm.calls.count("extract_map") > 3 and c.llm.calls.count("extract_reduce") == 1


async def test_followup_updates_instead_of_restarting_and_flags_extra_quote():
    c = ctx()
    p = Project(id="p", name="Plumbers")
    v1 = await build_initial(c, p, "Kickoff", "CLIENT: x")
    v1.status, v1.approved_by = "approved", "boss"
    p.versions.append(v1)
    c.llm.calls.clear()
    c.llm.markers = {"CLIENT:": [{"title": "dummy", "description": "dummy"}]}
    v2 = await update_from_followup(c, p, "Follow-up", "CLIENT: update")
    ch = v2.changes
    assert v2.version == 2 and v2.meetings == ["Kickoff", "Follow-up"]
    assert ch.new == ["R4"] and ch.removed == ["R3"] and ch.unchanged == ["R2"]
    assert [x["id"] for x in ch.changed] == ["R1"]
    # only the 2 touched items (R1 changed, R4 new) were re-estimated: not the whole project
    assert c.llm.calls.count("estimate") == 2
    assert c.llm.calls.count("feasibility") == 1   # R4 is not in the help center, so the Brain's "no" needs no LLM call
    # R4 (new, after approval) must be quoted extra; the removed logo gives a credit
    assert [e.requirement_id for e in ch.extra_quote] == ["R4"]
    assert ch.extra_quote[0].hours == 9.2            # 8h x 1.15 contingency
    assert ch.hours_delta == 0.0                     # +9.2h new payments, -9.2h dropped logo, search unchanged at 1h
    assert "Extra items" in v2.proposal_md and v2.status == "in_review"
    assert not any(r.active for r in v2.requirements if r.id == "R3")


async def test_brain_down_falls_back_to_custom_with_a_visible_note():
    v = await build_initial(ctx(down=True), Project(id="p", name="x"), "K", "CLIENT: x")
    assert all(f.approach == "custom" and "unreachable" in f.note for f in v.feasibility)


def test_approval_gate_blocks_export_until_human_approves(tmp_path):
    c = ctx()
    app = create_app(c, Store(str(tmp_path)))
    t = TestClient(app)
    pid = t.post("/api/projects", json={"name": "Plumbers"}).json()["id"]
    r = t.post(f"/api/projects/{pid}/transcripts", json={"title": "Kickoff", "text": "CLIENT: " + "search is bad " * 5})
    assert r.status_code == 200 and r.json()["status"] == "in_review"
    assert t.get(f"/api/projects/{pid}/versions/1/export").status_code == 409     # not approved yet
    assert t.post(f"/api/projects/{pid}/versions/1/approve", json={"approved_by": "A"}).status_code == 422  # name too short
    assert t.post(f"/api/projects/{pid}/versions/1/approve", json={"approved_by": "Asha"}).status_code == 200
    assert t.get(f"/api/projects/{pid}/versions/1/export").status_code == 200
    assert t.post(f"/api/projects/{pid}/versions/1/reject", json={"reason": "nope"}).status_code == 409  # cannot undo approval silently
    assert t.get("/api/projects/nope").status_code == 404


def test_blockers_need_explicit_acknowledgement(tmp_path):
    store = Store(str(tmp_path))
    app = create_app(ctx(), store)
    t = TestClient(app)
    pid = t.post("/api/projects", json={"name": "Plumbers"}).json()["id"]
    t.post(f"/api/projects/{pid}/transcripts", json={"text": "CLIENT: " + "x" * 30})
    p = store.get(pid)
    p.versions[0].review_notes.append({"severity": "blocker", "text": "R9 has no tasks"})
    store.save(p)
    assert t.post(f"/api/projects/{pid}/versions/1/approve", json={"approved_by": "Asha"}).status_code == 409
    assert t.post(f"/api/projects/{pid}/versions/1/approve", json={"approved_by": "Asha", "acknowledge_blockers": True}).status_code == 200
