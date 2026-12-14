import { config } from "./config.js";
import type { BrainFacts } from "./types.js";

export interface BrainApi { ask(question: string): Promise<BrainFacts> }

/** Task 2 never copies Task 1's code: it only talks to its HTTP API (POST /v1/ask). */
export class BrainClient implements BrainApi {
  constructor(private base = config.brainUrl, private key = config.brainKey) {}

  async ask(question: string): Promise<BrainFacts> {
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const ctrl = new AbortController();
        const timer = setTimeout(() => ctrl.abort(), 20_000);
        const res = await fetch(`${this.base}/v1/ask`, {
          method: "POST", signal: ctrl.signal,
          headers: { "content-type": "application/json", ...(this.key ? { "x-api-key": this.key } : {}) },
          body: JSON.stringify({ question }),
        });
        clearTimeout(timer);
        if (!res.ok) throw new Error(`brain ${res.status}`);
        const j = (await res.json()) as { answerable: boolean; answer: string; sources: { title: string; url: string }[]; task_id: number | null };
        return { available: true, answerable: j.answerable, answer: j.answer, sources: j.sources ?? [], taskId: j.task_id };
      } catch {
        await new Promise((r) => setTimeout(r, 400 * 2 ** attempt));
      }
    }
    // Brain is down: the agent must NOT invent facts. It drafts a holding reply and flags a human.
    return { available: false, answerable: false, answer: "", sources: [], taskId: null };
  }
}
