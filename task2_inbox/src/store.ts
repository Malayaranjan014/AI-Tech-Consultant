import fs from "node:fs";
import path from "node:path";
import { newAutonomy } from "./learning.js";
import type { Category, CategoryAutonomy, Correction, EmailRecord, RuleSet } from "./types.js";

interface State {
  emails: EmailRecord[];
  autonomy: Partial<Record<Category, CategoryAutonomy>>;
  rules: Partial<Record<Category, RuleSet>>;
  corrections: Correction[];
  editsSinceDistill: Partial<Record<Category, number>>;
}

/** Tiny JSON-file store (no database to install). Writes are atomic (tmp file + rename). */
export class Store {
  state: State = { emails: [], autonomy: {}, rules: {}, corrections: [], editsSinceDistill: {} };
  private file: string;

  constructor(dir: string, persist = true) {
    this.file = persist ? path.join(dir, "state.json") : "";
    if (this.file) {
      fs.mkdirSync(dir, { recursive: true });
      if (fs.existsSync(this.file)) this.state = JSON.parse(fs.readFileSync(this.file, "utf8")) as State;
    }
  }
  save(): void {
    if (!this.file) return;
    fs.writeFileSync(this.file + ".tmp", JSON.stringify(this.state));
    fs.renameSync(this.file + ".tmp", this.file);
  }
  autonomy(cat: Category): CategoryAutonomy { return (this.state.autonomy[cat] ??= newAutonomy()); }
  rules(cat: Category): RuleSet { return (this.state.rules[cat] ??= { version: 0, rules: [], history: [] }); }
}
