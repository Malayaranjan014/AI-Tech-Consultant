# AI Tech Consultant

One system for a software/service business: it **knows the product** (Task 1), **handles the inbox** (Task 2) and **turns meetings into scopes of work** (Task 3). Tasks 2 and 3 call Task 1 only through its HTTP API.

| Task | Folder | Language | Port | What it does |
|---|---|---|---|---|
| 1 Knowledge Brain | `task1_brain` | Python (FastAPI) | 8001 | Polite crawl of the help center, screenshots turned into searchable text, daily diff-sync, cited answers, "I don't know" → expert task → answer becomes memory |
| 2 Inbox Agent | `task2_inbox` | TypeScript (strict, Fastify) | 8002 | Classify email → ask Brain → draft in company voice → human sends/edits → agent learns; trusted kinds go automatic, and lose that if quality drops |
| 3 Meeting → Scope | `task3_scope` | Python (FastAPI) | 8003 | Extract needs from long transcripts → check product settings via Brain → estimate → proposal; a follow-up meeting updates the scope; human approval gate |

## Run (one command)
```bash
cp .env.example .env        # put your ANTHROPIC_API_KEY in it
./run_all.sh                # installs, seeds demo articles, starts all three
./run_all.sh test           # runs all test suites
```
Needs Python 3.11+ and Node 20+. Without a key, Tasks 1 and 2 run in **offline demo mode** (keyword stubs, not Claude) and Task 3 answers 503 until a key is set.

## Use
1. http://localhost:8001 → real crawl: tab **Updates → Check for changes now** (polite: 2 parallel requests, 1s gap, resumable). Ask questions in **Ask**; unanswered ones appear under **Expert tasks**.
2. http://localhost:8002 → **Load 10 sample emails**, send drafts as is / edited. Watch "Trust levels" on the left.
3. http://localhost:8003 → create a project, paste `task3_scope/samples/meeting1_kickoff.txt`, approve, then paste `meeting2_followup.txt`.

Task 1 API docs: http://localhost:8001/docs. Evals: `cd task1_brain && python -m evals.run_evals`, `cd task2_inbox && npm run eval`, `cd task3_scope && python -m evals.run_evals`.

## Documents
`DESIGN.md` (design and choices) · `EVALS.md` (test cases, models, quality/cost/speed) · `AI_LOG.md` (prompts and one rejection)
