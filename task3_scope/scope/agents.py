"""Six agents, each with one job and typed input/output. The pipeline (pipeline.py) is plain code that passes their outputs on."""
from __future__ import annotations

import asyncio
import json

from pydantic import BaseModel

from . import prompts as P
from .brain_client import BrainClient
from .chunking import chunk_transcript
from .config import Settings
from .llm import LLMLike
from .models import Approach, Feasibility, Question, RawReq, Requirement, Task


class ReqList(BaseModel):
    requirements: list[RawReq] = []


class ReconItem(RawReq):
    action: str  # unchanged | changed | new | removed
    matches_id: str | None = None


class ReconOut(BaseModel):
    items: list[ReconItem] = []


class QOut(BaseModel):
    questions: list[Question] = []


class FeasOut(BaseModel):
    approach: Approach
    note: str = ""


class EstOut(BaseModel):
    tasks: list[Task] = []


class NoteOut(BaseModel):
    notes: list[dict] = []


# 1. Extractor: map over chunks (cheap model, parallel), then reduce (smart model)
async def extract(llm: LLMLike, s: Settings, transcript: str) -> list[RawReq]:
    chunks = chunk_transcript(transcript, s.chunk_chars, s.chunk_overlap_lines)
    sem = asyncio.Semaphore(4)

    async def one(i: int, c: str) -> list[RawReq]:
        async with sem:
            out = await llm.json("extract_map", P.EXTRACT, f"TRANSCRIPT PART {i + 1}/{len(chunks)}:\n{c}", ReqList, fast=True)
            return out.requirements

    parts = await asyncio.gather(*(one(i, c) for i, c in enumerate(chunks)))
    flat = [r for p in parts for r in p]
    if len(chunks) == 1 or not flat:
        return flat
    merged = await llm.json("extract_reduce", P.MERGE, json.dumps([r.model_dump() for r in flat]), ReqList)
    return merged.requirements


# 1b. Change tracker (follow-up meetings)
async def reconcile(llm: LLMLike, existing: list[Requirement], new: list[RawReq]) -> ReconOut:
    payload = {"existing": [{"id": r.id, "title": r.title, "description": r.description} for r in existing],
               "new_transcript_requirements": [r.model_dump() for r in new]}
    return await llm.json("reconcile", P.RECONCILE, json.dumps(payload), ReconOut)


# 2. Clarifier
async def clarify(llm: LLMLike, reqs: list[Requirement]) -> list[Question]:
    targets = [r for r in reqs if r.vague or r.priority == "must"]
    if not targets:
        return []
    out = await llm.json("clarify", P.CLARIFY, json.dumps([r.model_dump() for r in targets]), QOut, fast=True)
    valid = {r.id for r in reqs}
    return [q for q in out.questions if q.requirement_id in valid]


# 3. Feasibility: asks the Knowledge Brain (Task 1 API) whether a product setting already solves it
async def feasibility(llm: LLMLike, brain: BrainClient, reqs: list[Requirement]) -> list[Feasibility]:
    sem = asyncio.Semaphore(4)

    async def one(r: Requirement) -> Feasibility:
        async with sem:
            a = await brain.ask(f"Can this be done with an existing setting or feature, and where? {r.title}. {r.description}")
            if not a.available:
                return Feasibility(requirement_id=r.id, approach="custom", note="Knowledge Brain unreachable: assumed custom work (verify)")
            if not a.answerable:
                return Feasibility(requirement_id=r.id, approach="custom", note="Not found in help center")
            f = await llm.json("feasibility", P.FEASIBILITY,
                               f"REQUIREMENT: {r.title}. {r.description}\nKNOWLEDGE BASE SAYS: {a.answer}", FeasOut, fast=True)
            return Feasibility(requirement_id=r.id, approach=f.approach, note=f.note, brain_answer=a.answer, sources=a.sources)

    return list(await asyncio.gather(*(one(r) for r in reqs)))


# 4. Estimator
async def estimate(llm: LLMLike, reqs: list[Requirement], feas: dict[str, Feasibility]) -> list[Task]:
    sem = asyncio.Semaphore(4)

    async def one(r: Requirement) -> list[Task]:
        f = feas[r.id]
        async with sem:
            out = await llm.json("estimate", P.ESTIMATE,
                                 f"REQUIREMENT {r.id}: {r.title}. {r.description}\nAPPROACH: {f.approach}\nNOTE: {f.note}", EstOut)
        for t in out.tasks:
            t.requirement_id = r.id
            t.is_config = t.is_config or f.approach == "existing_setting"
        return out.tasks

    return [t for ts in await asyncio.gather(*(one(r) for r in reqs)) for t in ts]


# 5. Writers (narrative only; numbers are added by code so the model can never change a price)
async def write_scope(llm: LLMLike, data: dict) -> str:
    return await llm.text("write_scope", P.SCOPE_DOC, json.dumps(data))


async def write_proposal(llm: LLMLike, data: dict) -> str:
    return await llm.text("write_proposal", P.PROPOSAL_DOC, json.dumps(data))


# 6. Senior reviewer
async def review(llm: LLMLike, data: dict) -> list[dict]:
    out = await llm.json("review", P.REVIEW, json.dumps(data), NoteOut)
    return [n for n in out.notes if n.get("severity") in ("blocker", "warning", "info")]
