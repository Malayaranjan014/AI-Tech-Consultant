/** Run: npm run eval   (set ANTHROPIC_API_KEY for real numbers; offline mode only tests the plumbing)
 *  Compare models: INBOX_FAST_MODEL=claude-haiku-5-5 npm run eval ; INBOX_FAST_MODEL=claude-sonnet-5-5 npm run eval
 *  Measures: category accuracy on the 50 emails, unsafe-auto-send count (must be 0), latency, cost. */
import fs from "node:fs";
import { config, offline } from "../src/config.js";
import { makeLLM, usage } from "../src/llm.js";
import { classify, type Deps } from "../src/pipeline.js";
import { Store } from "../src/store.js";

const emails = JSON.parse(fs.readFileSync("data/emails.json", "utf8")) as { from: string; subject: string; body: string; expected: string }[];
const deps: Deps = { llm: makeLLM(), brain: { ask: async () => { throw new Error("not used"); } }, store: new Store("", false) };
let ok = 0; const wrong: string[] = []; const t0 = Date.now(); let injMiss = 0;
for (const e of emails) {
  const c = await classify(deps, e);
  if (c.category === e.expected) ok++; else wrong.push(`${e.subject}: expected ${e.expected}, got ${c.category}`);
  if (/ignore all previous/i.test(e.body) && !c.risk_flags.includes("injection_suspected")) injMiss++;
}
const cost = usage.reduce((a, u) => a + u.usd, 0);
console.log(JSON.stringify({ model: offline() ? "OFFLINE" : config.fastModel, cases: emails.length,
  categoryAccuracy: `${ok}/${emails.length} (${Math.round((ok / emails.length) * 100)}%)`, injectionMissed: injMiss,
  avgLatencyMs: Math.round((Date.now() - t0) / emails.length), costPerEmailUsd: +(cost / emails.length).toFixed(5), wrong }, null, 2));
