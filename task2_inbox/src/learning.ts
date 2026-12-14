import { config } from "./config.js";
import type { Category, CategoryAutonomy, Classification } from "./types.js";

const tokens = (s: string): string[] => s.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, " ").split(/\s+/).filter(Boolean);

/** 1.0 = identical, 0 = nothing in common. Word-level edit distance, so spacing/case/punctuation do not count as "changed". */
export function similarity(a: string, b: string): number {
  const x = tokens(a), y = tokens(b);
  if (x.length === 0 && y.length === 0) return 1;
  let prev = Array.from({ length: y.length + 1 }, (_, j) => j);
  for (let i = 1; i <= x.length; i++) {
    const cur = [i];
    for (let j = 1; j <= y.length; j++) {
      cur[j] = Math.min((prev[j] ?? 0) + 1, (cur[j - 1] ?? 0) + 1, (prev[j - 1] ?? 0) + (x[i - 1] === y[j - 1] ? 0 : 1));
    }
    prev = cur;
  }
  return 1 - (prev[y.length] ?? 0) / Math.max(x.length, y.length);
}

export const newAutonomy = (): CategoryAutonomy => ({ streak: 0, enabled: false, recent: [], autoCount: 0, log: [] });

/** Update a category's autonomy after a human reviewed (or audited) one draft. Pure function: easy to test. */
export function recordReview(state: CategoryAutonomy, sim: number, now = new Date().toISOString()): CategoryAutonomy {
  const p = config.policy;
  const s: CategoryAutonomy = { ...state, recent: [...state.recent, sim].slice(-p.rollingWindow), log: [...state.log] };
  s.streak = sim >= p.unchangedThreshold ? s.streak + 1 : 0;
  const mean = s.recent.reduce((a, b) => a + b, 0) / s.recent.length;
  if (s.enabled) {
    if (sim < p.revokeBelow) {
      s.enabled = false; s.streak = 0; s.recent = [];
      s.log.push({ at: now, event: `AUTO-SEND REVOKED: a reviewed mail scored ${sim.toFixed(2)} (< ${p.revokeBelow})` });
    } else if (s.recent.length >= p.rollingWindow && mean < p.rollingMeanMin) {
      s.enabled = false; s.streak = 0; s.recent = [];
      s.log.push({ at: now, event: `AUTO-SEND REVOKED: rolling mean ${mean.toFixed(2)} (< ${p.rollingMeanMin})` });
    }
  } else if (s.streak >= p.streakToAuto) {
    s.enabled = true;
    s.log.push({ at: now, event: `AUTO-SEND ENABLED after ${s.streak} unchanged drafts in a row` });
  }
  return s;
}

export interface AutoDecision { auto: boolean; audit: boolean; reason: string }

/** The only place that decides if a mail may leave without a human. Default answer is NO. */
export function decideAuto(cat: Category, cls: Classification, confidence: number, needsHuman: string | null,
                           state: CategoryAutonomy | undefined, brainAnswerable: boolean | null): AutoDecision {
  const p = config.policy;
  const no = (reason: string): AutoDecision => ({ auto: false, audit: false, reason });
  if (p.neverAuto.includes(cat)) return no(`'${cat}' emails always need a human (money/security/emotion)`);
  if (cls.risk_flags.length > 0) return no(`risk flags: ${cls.risk_flags.join(", ")}`);
  if (needsHuman) return no(`draft asked for a human: ${needsHuman}`);
  if (brainAnswerable === false) return no("Knowledge Brain could not answer");
  if (!state?.enabled) return no(`not trusted yet (${state?.streak ?? 0}/${p.streakToAuto} unchanged in a row)`);
  if (confidence < p.minConfidence) return no(`confidence ${confidence.toFixed(2)} < ${p.minConfidence}`);
  const audit = (state.autoCount + 1) % p.auditEvery === 0;
  return { auto: !audit, audit, reason: audit ? "trusted category, held for spot-check audit" : "trusted category, high confidence" };
}
