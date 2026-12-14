"""Run (needs ANTHROPIC_API_KEY, and the Brain on :8001 for the feasibility part):  python -m evals.run_evals
Per case: did the Extractor find each expected need (keyword recall)? did it avoid inventing? cost + speed.
Then the follow-up flow on samples/: expects 1 new, 1 changed, 1 removed, 1 unchanged.
Compare models: SCOPE_SMART_MODEL=... python -m evals.run_evals   -> paste numbers into EVALS.md.
Add your own role-played transcripts as new CASES (aim for 20+: short, long, messy, contradicting, empty small-talk)."""
import asyncio
import json
import time
from pathlib import Path

from scope import agents
from scope.brain_client import BrainClient
from scope.config import Settings
from scope.llm import ClaudeLLM
from scope.models import Project
from scope.pipeline import Ctx, build_initial, update_from_followup

CASES = [
    {"name": "kickoff sample", "file": "samples/meeting1_kickoff.txt", "expect": ["search", "form", "logo"], "forbid": ["pricing page"]},
    {"name": "small talk only", "text": "CONSULTANT: Hi, how was the weekend?\nCLIENT: Great, we went hiking. Talk next week!", "expect": [], "forbid": ["build", "website"]},
    # add more here...
]


async def main() -> None:
    s = Settings()
    llm = ClaudeLLM(s)
    rows = []
    for c in CASES:
        text = c.get("text") or Path(c["file"]).read_text()
        t0 = time.perf_counter()
        reqs = await agents.extract(llm, s, text)
        blob = " ".join(f"{r.title} {r.description}" for r in reqs).lower()
        hit = sum(k in blob for k in c["expect"])
        bad = [k for k in c["forbid"] if k in blob]
        rows.append({"case": c["name"], "recall": f"{hit}/{len(c['expect'])}", "invented": bad, "n_reqs": len(reqs),
                     "sec": round(time.perf_counter() - t0, 1)})
    print(json.dumps(rows, indent=2))

    ctx = Ctx(llm, BrainClient(s), s)
    p = Project(id="eval", name="eval")
    v1 = await build_initial(ctx, p, "kickoff", Path("samples/meeting1_kickoff.txt").read_text())
    v1.status = "approved"
    p.versions.append(v1)
    v2 = await update_from_followup(ctx, p, "follow-up", Path("samples/meeting2_followup.txt").read_text())
    ch = v2.changes
    print(json.dumps({"followup": {"new": len(ch.new), "changed": len(ch.changed), "removed": len(ch.removed),
                                   "unchanged": len(ch.unchanged), "extra_quote_h": [e.hours for e in ch.extra_quote]},
                      "total_cost_usd": round(llm.cost_usd, 4), "calls": len(llm.log)}, indent=2))


asyncio.run(main())
