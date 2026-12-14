# DESIGN (draft: rewrite the problem section in your own words, fill in real numbers after running evals)

## The problem
Code got 10x cheaper, so an agency must do 10-20x more projects with the same people. The slow parts are knowing the product, answering mail and scoping. This system takes those over, with a human approving anything that matters.

## How the three tasks connect
```
 help center --crawl/diff--> [1 Knowledge Brain :8001] <-- expert answers
                               ^ POST /v1/ask          ^ POST /v1/ask
                 +-------------+                       +--------------+
      [2 Inbox Agent :8002]                        [3 Scope team :8003]
      email > classify > facts > draft > human     transcript > extract > feasibility > estimate > proposal > human
```

## Features chosen, and why
- **Brain search**: BM25 (SQLite FTS5), not a vector DB. A help center of hundreds of pages is small; keyword search is explainable and free. Embeddings are a one-function swap in `retrieve.py`. Image captions are stored as chunks tied to their article, because screenshots carry answers.
- **Brain safety**: a broken or empty sitemap can never wipe memory (removals are skipped if the sitemap shrinks by more than half). A removed article loses its chunks at once.
- **Expert loop**: unknown question → de-duplicated task → expert answer becomes a searchable document marked "expert" and preferred over older articles.
- **Inbox**: "same kind" = category. "Without changing" = word-level similarity >= 0.97. 20 in a row → automatic. Refund, complaint, billing and account mails are never automatic. Every 5th automatic mail is held as an audit. One audited mail below 0.90, or a rolling mean (last 20) below 0.95, revokes the freedom.
- **Self-improvement**: the last 3 human corrections go into the next prompt; every 5 edits Claude distills at most 6 style rules. Rules are versioned, each email stores the version it used, metrics group quality by version, and `POST /api/rules/:cat/rollback` undoes a version.
- **Scope**: agents = extractor, change tracker, clarifier, feasibility checker (calls Brain), estimator, writers, senior reviewer. Long transcripts: map (cheap model, parallel chunks) then reduce. A follow-up updates the last version and re-estimates only new or changed items. Anything new after the approved version is listed as **quote extra**. Hours and prices in the proposal are computed by code, never by the model.

## Dropped, and why
Real email sending (stub in `pipeline.ts`), vector search, multi-tenant login, hand-editing estimates in the UI, hosted deploy. Each is days of work and none changes the core idea.

## Model choices (fill in from your evals)
Haiku-class for classify, chunk extraction, captions, feasibility. Sonnet-class for drafting, merge, estimate, writing, review. Justify each with 20-30 cases using the `evals/` scripts. Put real prices in `.env`.

## What breaks / honest limits
- Offline stubs are not Claude: never quote their accuracy.
- Crawler HTML selectors are generic: check them against the real Brilliant Directories pages and adjust `parser.py`.
- Similarity counts words, so a one-word change that flips a fact scores high. Keep the never-automatic list and the audits.
- Hour estimates are model guesses: calibrate them against your real past projects.

## Next
Embeddings and reranking, per-customer memory, Gmail/SMTP sending, editable estimates.
