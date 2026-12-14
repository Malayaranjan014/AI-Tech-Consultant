"""Every hand-off between agents is one of these typed objects. No free text passes between agents."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

Priority = Literal["must", "should", "could"]
Approach = Literal["existing_setting", "custom", "hybrid"]
Status = Literal["draft", "in_review", "approved", "rejected"]


class RawReq(BaseModel):
    title: str = Field(max_length=120)
    description: str = Field(max_length=800)
    client_quote: str = Field(default="", max_length=400)
    priority: Priority = "should"
    vague: bool = False


class Requirement(RawReq):
    id: str
    active: bool = True
    origin_version: int = 1
    changed_version: int | None = None


class Question(BaseModel):
    requirement_id: str
    question: str
    why: str = ""


class Feasibility(BaseModel):
    requirement_id: str
    approach: Approach
    note: str = ""
    brain_answer: str = ""
    sources: list[str] = []


class Task(BaseModel):
    id: str = ""
    requirement_id: str = ""
    title: str
    role: Literal["dev", "designer", "pm", "qa"] = "dev"
    hours_min: float = Field(ge=0)
    hours_likely: float = Field(ge=0)
    hours_max: float = Field(ge=0)
    is_config: bool = False

    @model_validator(mode="after")
    def ordered(self) -> "Task":
        if not (self.hours_min <= self.hours_likely <= self.hours_max):
            raise ValueError("need hours_min <= hours_likely <= hours_max")
        return self


class ExtraItem(BaseModel):
    requirement_id: str
    title: str
    hours: float
    reason: str


class ChangeSet(BaseModel):
    new: list[str] = []
    changed: list[dict] = []        # {id, title, hours_before, hours_after}
    removed: list[str] = []
    unchanged: list[str] = []
    extra_quote: list[ExtraItem] = []   # outside the agreed scope -> quote extra
    hours_delta: float = 0.0


class Scope(BaseModel):
    version: int
    meetings: list[str] = []
    requirements: list[Requirement] = []
    questions: list[Question] = []
    feasibility: list[Feasibility] = []
    tasks: list[Task] = []
    assumptions: list[str] = []
    scope_md: str = ""
    proposal_md: str = ""
    review_notes: list[dict] = []       # {severity: blocker|warning|info, text}
    changes: ChangeSet | None = None
    status: Status = "draft"
    approved_by: str | None = None
    cost_usd: float = 0.0

    def active(self) -> list[Requirement]:
        return [r for r in self.requirements if r.active]

    def hours_for(self, rid: str) -> float:
        return sum(t.hours_likely for t in self.tasks if t.requirement_id == rid)

    def total_hours(self, contingency: float) -> float:
        return round(sum(self.hours_for(r.id) for r in self.active()) * (1 + contingency), 1)


class Project(BaseModel):
    id: str
    name: str
    client: str = ""
    versions: list[Scope] = []

    def baseline(self) -> Scope | None:
        """The last version a human approved. Anything beyond it is 'outside agreed scope'."""
        ok = [v for v in self.versions if v.status == "approved"]
        return ok[-1] if ok else None
