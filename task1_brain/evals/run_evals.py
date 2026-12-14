"""Run:  python -m evals.run_evals   (from task1_brain/)
Measures per case: answerable correct?, answer contains key facts?, right source cited?, latency, cost.
Compare models:  BRAIN_ANSWER_MODEL=claude-haiku-5-5 python -m evals.run_evals
Add 10+ more cases to cases.json (aim for 20-30 per model decision) using real Brilliant Directories questions."""
import asyncio
import json
import statistics
import time
from pathlib import Path

from brain.answer import ask
from brain.config import get_settings
from brain.db import DB
from brain.llm import LLM


async def main() -> None:
    s = get_settings()
    db = DB(s.db_path)
    llm = LLM(s, db)
    cases = json.loads((Path(__file__).parent / "cases.json").read_text())
    ok_flag = ok_facts = ok_src = n_pos = 0
    lat: list[float] = []
    cost0 = db.q("SELECT COALESCE(SUM(cost_usd),0) FROM usage")[0][0]
    for c in cases:
        t = time.perf_counter()
        a = await ask(db, llm, c["q"], create_human_task=False)
        lat.append(time.perf_counter() - t)
        ok_flag += a.answerable == c["expect_answerable"]
        if c["expect_answerable"]:
            n_pos += 1
            ok_facts += all(w.lower() in a.answer.lower() for w in c.get("must_contain", []))
            ok_src += any(c["source_contains"] in src["url"] for src in a.sources)
    cost = db.q("SELECT COALESCE(SUM(cost_usd),0) FROM usage")[0][0] - cost0
    print(json.dumps({
        "model": s.answer_model if not s.offline else "OFFLINE", "cases": len(cases),
        "answerable_decision_correct": f"{ok_flag}/{len(cases)}",
        "facts_present": f"{ok_facts}/{n_pos}", "right_source_cited": f"{ok_src}/{n_pos}",
        "p50_latency_s": round(statistics.median(lat), 2), "max_latency_s": round(max(lat), 2),
        "cost_per_question_usd": round(cost / len(cases), 5)}, indent=2))


asyncio.run(main())
