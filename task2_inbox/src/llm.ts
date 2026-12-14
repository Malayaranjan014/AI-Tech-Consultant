import Anthropic from "@anthropic-ai/sdk";
import { z } from "zod";
import { config, offline } from "./config.js";

export interface UsageRow { purpose: string; model: string; inTok: number; outTok: number; usd: number; ms: number }
export const usage: UsageRow[] = [];

export interface JsonCall<T> {
  purpose: string; model: string; system: string; user: string; schema: z.ZodType<T>; maxTokens?: number;
}
export interface LLM { json<T>(c: JsonCall<T>): Promise<T> }

const priceOf = (model: string) => (model === config.fastModel ? config.prices.fast : config.prices.draft);

function extractJson(raw: string): unknown {
  const m = raw.match(/\{[\s\S]*\}/);
  if (!m) throw new Error("no JSON object in model output");
  return JSON.parse(m[0]);
}

export class ClaudeLLM implements LLM {
  private client = new Anthropic({ apiKey: config.anthropicKey });

  async json<T>(c: JsonCall<T>): Promise<T> {
    let lastErr = "";
    for (let attempt = 0; attempt < 3; attempt++) {
      const t0 = Date.now();
      try {
        const res = await this.client.messages.create({
          model: c.model,
          max_tokens: c.maxTokens ?? 900,
          system: c.system + "\nReply with ONE JSON object and nothing else.",
          messages: [{ role: "user", content: lastErr ? `${c.user}\n\nYour previous reply was invalid (${lastErr}). Fix it.` : c.user }],
        });
        const p = priceOf(c.model);
        usage.push({ purpose: c.purpose, model: c.model, inTok: res.usage.input_tokens, outTok: res.usage.output_tokens,
          usd: (res.usage.input_tokens * p.in + res.usage.output_tokens * p.out) / 1e6, ms: Date.now() - t0 });
        const text = res.content.map((b) => (b.type === "text" ? b.text : "")).join("");
        return c.schema.parse(extractJson(text));      // schema-validated output, or retry with the error
      } catch (e) {
        lastErr = e instanceof Error ? e.message.slice(0, 200) : "unknown";
        await new Promise((r) => setTimeout(r, 500 * 2 ** attempt));
      }
    }
    throw new Error(`LLM call '${c.purpose}' failed after 3 tries: ${lastErr}`);
  }
}

/** Deterministic stand-in used when there is no API key: lets you demo, test and CI the whole flow. */
export class OfflineLLM implements LLM {
  async json<T>(c: JsonCall<T>): Promise<T> {
    const u = c.user.toLowerCase();
    let out: unknown;
    if (c.purpose === "classify") out = offlineClassify(c.user);
    else if (c.purpose === "distill") out = { rules: ["Keep replies under 120 words.", "Always name the exact menu path."] };
    else {
      const facts = /FACTS:\n([\s\S]*?)\n\nCUSTOMER EMAIL/.exec(c.user)?.[1] ?? "";
      const has = facts.trim().length > 0 && !facts.includes("NO FACTS");
      const name = /Hi ([A-Za-z]+)/.exec(c.user)?.[1] ?? "there";
      out = {
        subject: "Re: " + (/SUBJECT: (.*)/.exec(c.user)?.[1] ?? "your message"),
        body: has ? `Hi ${name},\n\nThanks for reaching out. ${facts.trim()}\n\nBest regards,\nSupport Team`
                  : `Hi ${name},\n\nThanks for your message. I am checking this and will get back to you shortly.\n\nBest regards,\nSupport Team`,
        confidence: has ? 0.85 : 0.3,
        needs_human_reason: has ? null : "No supporting facts found",
      };
      void u;
    }
    return c.schema.parse(out);
  }
}

export function offlineClassify(text: string): unknown {
  const t = text.toLowerCase();
  const risk: string[] = [];
  if (/(ignore (all|your|previous)|system prompt|reveal your)/.test(t)) risk.push("injection_suspected");
  if (/(lawyer|sue |legal action|chargeback)/.test(t)) risk.push("legal_threat");
  if (/(refund|money back)/.test(t)) risk.push("refund_money");
  if (/(unacceptable|worst|furious|terrible)/.test(t)) risk.push("angry_customer");
  const pick = (): string => {
    if (risk.includes("injection_suspected")) return "other";
    if (/(refund|money back)/.test(t)) return "refund";
    if (/(unacceptable|worst|furious|terrible|disappointed|complain)/.test(t)) return "complaint";
    if (/(quote|how much would|price for|estimate)/.test(t)) return "quote";
    if (/(invoice|charged|billing|payment failed)/.test(t)) return "billing";
    if (/(password|locked out|cannot log in|can't log in|login)/.test(t)) return "account_access";
    if (/(following up|any update|checking in|still waiting)/.test(t)) return "follow_up";
    if (/(would be great if|feature request|can you add|please add)/.test(t)) return "feature_request";
    if (/(build|new website|new project|redesign|custom development)/.test(t)) return "new_project";
    if (/(how do i|how can i|where (do|can) i|can i)/.test(t)) return "how_to";
    return "other";
  };
  const category = pick();
  const subject = /SUBJECT: (.*)/.exec(text)?.[1] ?? "";
  const body = /BODY:\n([\s\S]*)/.exec(text)?.[1] ?? text;
  return {
    category, urgency: /(urgent|asap|immediately)/.test(t) ? "high" : "normal",
    summary: (subject + ". " + body).slice(0, 200),
    kb_question: ["how_to", "feature_request", "other"].includes(category) || category === "new_project" ? body.slice(0, 300) : null,
    risk_flags: risk,
  };
}

export const makeLLM = (): LLM => (offline() ? new OfflineLLM() : new ClaudeLLM());
