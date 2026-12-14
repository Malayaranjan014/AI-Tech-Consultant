export const config = {
  anthropicKey: process.env["ANTHROPIC_API_KEY"] ?? "",
  fastModel: process.env["INBOX_FAST_MODEL"] ?? "claude-haiku-5-5",     // classification: cheap + quick
  draftModel: process.env["INBOX_DRAFT_MODEL"] ?? "claude-sonnet-5-5",  // drafting: quality matters
  brainUrl: process.env["BRAIN_URL"] ?? "http://localhost:8001",
  brainKey: process.env["BRAIN_API_KEY"] ?? "",
  dataDir: process.env["INBOX_DATA_DIR"] ?? "./data/state",
  port: Number(process.env["PORT"] ?? 8002),
  // Autonomy policy: change these numbers to be more or less strict.
  policy: {
    streakToAuto: 20,         // brief: 20 unchanged drafts in a row
    unchangedThreshold: 0.97, // similarity >= this counts as "without changing"
    revokeBelow: 0.9,         // one reviewed/audited mail below this -> freedom lost at once
    rollingWindow: 20,
    rollingMeanMin: 0.95,     // mean of last 20 below this -> freedom lost
    minConfidence: 0.8,       // model confidence needed to auto-send
    auditEvery: 5,            // every 5th auto-send is held for a human spot-check
    neverAuto: ["refund", "complaint", "billing", "account_access"] as string[],
  },
  prices: { // USD per 1M tokens, fill from the Anthropic pricing page
    fast: { in: Number(process.env["PRICE_FAST_IN"] ?? 1), out: Number(process.env["PRICE_FAST_OUT"] ?? 5) },
    draft: { in: Number(process.env["PRICE_DRAFT_IN"] ?? 3), out: Number(process.env["PRICE_DRAFT_OUT"] ?? 15) },
  },
};
export const offline = (): boolean => !config.anthropicKey;
