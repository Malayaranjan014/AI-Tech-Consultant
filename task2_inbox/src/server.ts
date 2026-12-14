import fs from "node:fs";
import Fastify from "fastify";
import { z } from "zod";
import { BrainClient } from "./brain.js";
import { config, offline } from "./config.js";
import { makeLLM, usage } from "./llm.js";
import { metrics, processEmail, recordFeedback, rollbackRules, type Deps } from "./pipeline.js";
import { Store } from "./store.js";
import { CategorySchema } from "./types.js";

export function buildApp(deps: Deps) {
  const app = Fastify({ logger: false });
  const InSchema = z.object({ from: z.string().min(1).max(200), subject: z.string().max(300), body: z.string().min(1).max(20000) });

  app.get("/", async (_, reply) => reply.type("text/html").send(fs.readFileSync("public/index.html", "utf8")));
  app.get("/api/health", async () => ({ ok: true, offlineMode: offline(), models: { fast: config.fastModel, draft: config.draftModel } }));

  app.post("/api/emails", async (req, reply) => {
    const p = InSchema.safeParse(req.body);
    if (!p.success) return reply.code(400).send({ error: p.error.flatten() });
    return processEmail(deps, p.data);
  });
  app.post("/api/emails/seed", async (req) => {
    const n = z.object({ limit: z.number().int().min(1).max(100).default(10) }).parse(req.body ?? {}).limit;
    const all = JSON.parse(fs.readFileSync("data/emails.json", "utf8")) as { from: string; subject: string; body: string }[];
    const out = [];
    for (const e of all.slice(0, n)) out.push(await processEmail(deps, e));
    return { added: out.length };
  });
  app.get("/api/emails", async () => deps.store.state.emails.slice(0, 200));

  app.post<{ Params: { id: string } }>("/api/emails/:id/feedback", async (req, reply) => {
    const p = z.object({ action: z.enum(["sent_as_is", "edited", "rewrote"]), finalBody: z.string().max(8000).optional() }).safeParse(req.body);
    if (!p.success) return reply.code(400).send({ error: p.error.flatten() });
    try { return await recordFeedback(deps, req.params.id, p.data.action, p.data.finalBody); }
    catch (e) { return reply.code(409).send({ error: (e as Error).message }); }
  });

  app.get("/api/autonomy", async () => ({ autonomy: deps.store.state.autonomy, rules: deps.store.state.rules, policy: config.policy }));
  app.get("/api/metrics", async () => ({ ...metrics(deps), llmCostUsd: usage.reduce((a, u) => a + u.usd, 0) }));
  app.post<{ Params: { cat: string } }>("/api/rules/:cat/rollback", async (req, reply) => {
    const cat = CategorySchema.safeParse(req.params.cat);
    const v = z.object({ version: z.number().int().min(0) }).safeParse(req.body);
    if (!cat.success || !v.success) return reply.code(400).send({ error: "bad input" });
    try { rollbackRules(deps, cat.data, v.data.version); return { ok: true }; }
    catch (e) { return reply.code(404).send({ error: (e as Error).message }); }
  });
  return app;
}

if (process.argv[1]?.endsWith("server.ts")) {
  const deps: Deps = { llm: makeLLM(), brain: new BrainClient(), store: new Store(config.dataDir) };
  buildApp(deps).listen({ port: config.port, host: "0.0.0.0" }).then(() =>
    console.log(`Inbox Agent on http://localhost:${config.port} ${offline() ? "(OFFLINE mode: no API key)" : ""}`));
}
