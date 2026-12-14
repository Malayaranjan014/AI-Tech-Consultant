"""The hand-offs. Plain code that moves typed objects between agents. Nothing is sent to a client: the result is a DRAFT for a human."""
from __future__ import annotations

import copy
from dataclasses import dataclass

from . import agents
from .brain_client import BrainClient
from .config import Settings
from .diff import compute_changes
from .llm import LLMLike
from .models import Project, Requirement, Scope, Task


@dataclass
class Ctx:
    llm: LLMLike
    brain: BrainClient
    s: Settings


def _next_id(prefix: str, existing: list[str]) -> str:
    n = max([int(x[len(prefix):]) for x in existing if x.startswith(prefix) and x[len(prefix):].isdigit()] or [0])
    return f"{prefix}{n + 1}"


def _renumber_tasks(scope: Scope) -> None:
    ids = [t.id for t in scope.tasks if t.id]
    for t in scope.tasks:
        if not t.id:
            t.id = _next_id("T", ids)
            ids.append(t.id)


def pricing_table(scope: Scope, s: Settings) -> str:
    """Numbers come from code, never from the model."""
    rows = ["| Item | Approach | Hours (likely) | Price (USD) |", "|---|---|---:|---:|"]
    f = 1 + s.contingency
    appr = {x.requirement_id: x.approach for x in scope.feasibility}
    for r in scope.active():
        h = round(scope.hours_for(r.id) * f, 1)
        rows.append(f"| {r.title} | {appr.get(r.id, 'custom').replace('_', ' ')} | {h} | {round(h * s.rate):,} |")
    tot = scope.total_hours(s.contingency)
    rows.append(f"| **Total** (incl. {int(s.contingency * 100)}% contingency) | | **{tot}** | **{round(tot * s.rate):,}** |")
    return "\n".join(rows)


def _review_data(scope: Scope) -> dict:
    return {"requirements": [r.model_dump() for r in scope.active()],
            "feasibility": [f.model_dump(exclude={"brain_answer"}) for f in scope.feasibility],
            "tasks": [t.model_dump() for t in scope.tasks], "assumptions": scope.assumptions}


def deterministic_review(scope: Scope) -> list[dict]:
    notes: list[dict] = []
    active = {r.id for r in scope.active()}
    for r in scope.active():
        if not any(t.requirement_id == r.id for t in scope.tasks):
            notes.append({"severity": "blocker", "text": f"{r.id} '{r.title}' has no tasks, so it is not estimated"})
        if r.vague and any(q.requirement_id == r.id for q in scope.questions):
            notes.append({"severity": "warning", "text": f"{r.id} '{r.title}' is vague: ask the client the open questions before sending"})
    for t in scope.tasks:
        if t.requirement_id not in active:
            notes.append({"severity": "blocker", "text": f"task {t.id} points to a requirement that is not in scope"})
        if t.hours_likely > 16:
            notes.append({"severity": "warning", "text": f"task {t.id} '{t.title}' is {t.hours_likely}h: split it"})
    if scope.active() and not scope.tasks:
        notes.append({"severity": "blocker", "text": "no tasks at all"})
    return notes


async def _enrich(c: Ctx, scope: Scope, only: set[str] | None) -> None:
    """Feasibility -> estimate -> questions, only for the requirement ids in `only` (None = all)."""
    reqs = [r for r in scope.active() if only is None or r.id in only]
    if not reqs:
        return
    feas = await agents.feasibility(c.llm, c.brain, reqs)
    scope.feasibility = [f for f in scope.feasibility if f.requirement_id not in {r.id for r in reqs}] + feas
    fmap = {f.requirement_id: f for f in scope.feasibility}
    tasks = await agents.estimate(c.llm, reqs, fmap)
    scope.tasks = [t for t in scope.tasks if t.requirement_id not in {r.id for r in reqs}] + tasks
    _renumber_tasks(scope)
    qs = await agents.clarify(c.llm, reqs)
    scope.questions = [q for q in scope.questions if q.requirement_id not in {r.id for r in reqs}] + qs


async def _finalize(c: Ctx, project: Project, scope: Scope) -> Scope:
    data = {"project": project.name, "client": project.client, "requirements": [r.model_dump() for r in scope.active()],
            "feasibility": [f.model_dump(exclude={"brain_answer"}) for f in scope.feasibility],
            "open_questions": [q.model_dump() for q in scope.questions], "assumptions": scope.assumptions,
            "changes": scope.changes.model_dump() if scope.changes else None}
    scope.scope_md = await agents.write_scope(c.llm, data)
    narrative = await agents.write_proposal(c.llm, data)
    extra = ""
    if scope.changes and scope.changes.extra_quote:
        extra = "\n\n### Extra items (outside the approved scope)\n| Item | Reason | Extra hours | Extra price (USD) |\n|---|---|---:|---:|\n" + "\n".join(
            f"| {e.title} | {e.reason} | {e.hours} | {round(e.hours * c.s.rate):,} |" for e in scope.changes.extra_quote)
    scope.proposal_md = f"{narrative}\n\n## Investment\n{pricing_table(scope, c.s)}{extra}\n"
    notes = deterministic_review(scope)
    try:
        notes += await agents.review(c.llm, _review_data(scope))
    except Exception as e:  # noqa: BLE001  the AI reviewer is a bonus; the deterministic checks already ran
        notes.append({"severity": "info", "text": f"AI reviewer unavailable: {e}"})
    scope.review_notes = notes
    scope.status = "in_review"   # a human must approve. Nothing is exported before that.
    scope.cost_usd = round(getattr(c.llm, "cost_usd", 0.0), 4)
    return scope


async def build_initial(c: Ctx, project: Project, title: str, transcript: str) -> Scope:
    raw = await agents.extract(c.llm, c.s, transcript)
    scope = Scope(version=len(project.versions) + 1, meetings=[title])
    ids: list[str] = []
    for r in raw:
        rid = _next_id("R", ids)
        ids.append(rid)
        scope.requirements.append(Requirement(id=rid, origin_version=scope.version, **r.model_dump()))
    await _enrich(c, scope, None)
    return await _finalize(c, project, scope)


async def update_from_followup(c: Ctx, project: Project, title: str, transcript: str) -> Scope:
    """Update, do not restart: copy the latest version, apply only what the new meeting changed, re-estimate only those items."""
    prev = project.versions[-1]
    scope = copy.deepcopy(prev)
    scope.version, scope.status, scope.approved_by = prev.version + 1, "draft", None
    scope.meetings = prev.meetings + [title]
    scope.review_notes, scope.changes = [], None

    raw = await agents.extract(c.llm, c.s, transcript)
    recon = await agents.reconcile(c.llm, scope.active(), raw)
    touched: set[str] = set()
    by_id = {r.id: r for r in scope.requirements}
    ids = [r.id for r in scope.requirements]
    for it in recon.items:
        base = it.model_dump(exclude={"action", "matches_id"})
        if it.action == "new" or (it.action in ("changed", "unchanged") and it.matches_id not in by_id):
            rid = _next_id("R", ids)
            ids.append(rid)
            scope.requirements.append(Requirement(id=rid, origin_version=scope.version, **base))
            touched.add(rid)
        elif it.action == "changed":
            r = by_id[it.matches_id]  # type: ignore[index]
            for k, v in base.items():
                setattr(r, k, v)
            r.changed_version = scope.version
            touched.add(r.id)
        elif it.action == "removed" and it.matches_id in by_id:
            by_id[it.matches_id].active = False  # type: ignore[index]
            scope.tasks = [t for t in scope.tasks if t.requirement_id != it.matches_id]
    await _enrich(c, scope, touched)   # only new/changed items are re-estimated
    scope.changes = compute_changes(project.baseline() or prev, scope, c.s.contingency)
    return await _finalize(c, project, scope)
