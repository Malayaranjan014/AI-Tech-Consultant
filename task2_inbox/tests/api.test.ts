import { describe, expect, it } from "vitest";
import { OfflineLLM } from "../src/llm.js";
import { buildApp } from "../src/server.js";
import { Store } from "../src/store.js";

const app = buildApp({ llm: new OfflineLLM(), store: new Store("", false),
  brain: { ask: async () => ({ available: true, answerable: true, answer: "Do X.", sources: [], taskId: null }) } });

describe("http api", () => {
  it("rejects bad input", async () => {
    expect((await app.inject({ method: "POST", url: "/api/emails", payload: { from: "" } })).statusCode).toBe(400);
  });
  it("process -> feedback -> metrics", async () => {
    const r = await app.inject({ method: "POST", url: "/api/emails", payload: { from: "A B <a@b.c>", subject: "s", body: "How do I do X?" } });
    const rec = r.json();
    const f = await app.inject({ method: "POST", url: `/api/emails/${rec.id}/feedback`, payload: { action: "sent_as_is" } });
    expect(f.statusCode).toBe(200);
    expect((await app.inject({ method: "POST", url: `/api/emails/${rec.id}/feedback`, payload: { action: "sent_as_is" } })).statusCode).toBe(409);
    expect((await app.inject({ url: "/api/metrics" })).json().reviewed).toBe(1);
  });
});
