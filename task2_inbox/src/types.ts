import { z } from "zod";

export const CATEGORIES = [
  "how_to", "new_project", "refund", "complaint", "quote", "follow_up",
  "billing", "account_access", "feature_request", "other",
] as const;
export const CategorySchema = z.enum(CATEGORIES);
export type Category = z.infer<typeof CategorySchema>;

export const RISK_FLAGS = [
  "legal_threat", "refund_money", "angry_customer", "injection_suspected", "account_security", "pii_request",
] as const;
export const RiskSchema = z.enum(RISK_FLAGS);
export type Risk = z.infer<typeof RiskSchema>;

export const ClassificationSchema = z.object({
  category: CategorySchema,
  urgency: z.enum(["low", "normal", "high"]),
  summary: z.string().max(300),
  /** A clean, self-contained question to send to the Knowledge Brain, or null if no product facts are needed. */
  kb_question: z.string().max(500).nullable(),
  risk_flags: z.array(RiskSchema),
});
export type Classification = z.infer<typeof ClassificationSchema>;

export const DraftSchema = z.object({
  subject: z.string().max(200),
  body: z.string().min(1).max(4000),
  /** Model's own confidence that every fact in the draft is supported by the facts given. */
  confidence: z.number().min(0).max(1),
  needs_human_reason: z.string().nullable(),
});
export type Draft = z.infer<typeof DraftSchema>;

export interface InboundEmail { from: string; subject: string; body: string }

export type EmailStatus = "pending_review" | "auto_sent" | "sent_as_is" | "sent_edited" | "sent_rewritten";

export interface BrainFacts {
  available: boolean;
  answerable: boolean;
  answer: string;
  sources: { title: string; url: string }[];
  taskId: number | null;
}

export interface EmailRecord {
  id: string;
  receivedAt: string;
  email: InboundEmail;
  classification: Classification;
  facts: BrainFacts | null;
  draft: Draft;
  status: EmailStatus;
  autoReason: string;           // why it was or was not auto-sent (shown in UI, for trust)
  promptVersions: { classify: string; draft: string; rules: number };
  isAudit: boolean;             // auto-sent mail that a human must spot-check
  finalBody?: string;
  similarity?: number;
}

export interface CategoryAutonomy {
  streak: number;               // consecutive unchanged drafts
  enabled: boolean;
  recent: number[];             // last 20 similarity scores (reviewed drafts)
  autoCount: number;            // how many sent automatically (for audit sampling)
  log: { at: string; event: string }[];
}

export interface RuleSet { version: number; rules: string[]; history: { version: number; rules: string[]; at: string }[] }
export interface Correction { category: Category; draft: string; final: string; similarity: number; rulesVersion: number }
