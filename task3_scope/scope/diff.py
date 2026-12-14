"""Deterministic change tracking: what changed, what is new, what is outside the agreed scope."""
from __future__ import annotations

from .models import ChangeSet, ExtraItem, Scope


def compute_changes(baseline: Scope | None, new: Scope, contingency: float) -> ChangeSet:
    """`baseline` = last APPROVED version. Anything the client adds after approval is outside agreed scope -> quote extra."""
    if baseline is None:
        return ChangeSet(new=[r.id for r in new.active()])
    base = {r.id: r for r in baseline.active()}
    cur = {r.id: r for r in new.active()}
    cs = ChangeSet()
    f = 1 + contingency
    for rid, r in cur.items():
        if rid not in base:
            cs.new.append(rid)
            h = round(new.hours_for(rid) * f, 1)
            cs.extra_quote.append(ExtraItem(requirement_id=rid, title=r.title, hours=h, reason="New request after the approved scope"))
            cs.hours_delta += h
        elif r.changed_version == new.version:
            before, after = round(baseline.hours_for(rid) * f, 1), round(new.hours_for(rid) * f, 1)
            cs.changed.append({"id": rid, "title": r.title, "hours_before": before, "hours_after": after})
            cs.hours_delta += after - before
            if after > before:
                cs.extra_quote.append(ExtraItem(requirement_id=rid, title=r.title, hours=round(after - before, 1),
                                                reason="Existing item grew beyond the approved estimate"))
        else:
            cs.unchanged.append(rid)
    for rid, r in base.items():
        if rid not in cur:
            cs.removed.append(rid)
            cs.hours_delta -= round(baseline.hours_for(rid) * f, 1)
    cs.hours_delta = round(cs.hours_delta, 1)
    return cs
