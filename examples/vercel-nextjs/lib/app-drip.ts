import "server-only";
import type { ActivityReport } from "tenkyu";

// ===== PLACEHOLDER: REPLACE WITH YOUR OWN DATABASE (Ginga plan only) =====
// What lib/drip.ts needs from your storage to release held credit. Fractions are shares of your FULL grant.
// You also record use yourself: wherever your product spends credits, add to the user's running totals (requests,
// distinct prompts, sessions, active minutes, credits spent). Hash prompts with YOUR secret (HMAC-SHA256); the text
// never goes to Tenkyu. Using Supabase? Use the SQL and the tenkyu-drip function of ../supabase-edge-function instead.

/** A user with held credit and their running totals, ready to report. */
export interface DueUsage {
  userId: string;
  /** `decision_id` from the check, and the running totals. `credits_used` is a share of the FULL grant (credits spent / GRANT). */
  report: ActivityReport;
  /** What you granted at sign-up (`CreditGrant.dripNow`), and what /v1/earn-back released so far. */
  dripNow: number;
  earnBackExtra: number;
}

export interface DripStore {
  /** Users with a drip and at least one request, not reported in the last day, not stopped. A few hundred per run is plenty. */
  dueForActivity(): Promise<DueUsage[]>;
  /**
   * Tenkyu released up to `releasedTotal` (everything so far). Store it (never lower) and set the user's credits to
   * `round(GRANT * min(1, dripNow + releasedTotal + earnBackExtra))`, never lower than they are. Record the report time.
   */
  saveRelease(userId: string, releasedTotal: number): Promise<void>;
  /** Not Ginga (any more), unknown decision, or nothing held: stop reporting for this user. */
  stopReporting(userId: string): Promise<void>;
  /** Review sign-ups (`earnBackRequires === "email"`) whose email YOUR app has confirmed and that were not released yet. */
  dueForEarnBack(): Promise<{ userId: string }[]>;
  /** Grant `GRANT * extraCreditFraction` once and mark the user done (0 when Tenkyu said `granted: false`: that is final too). */
  saveEarnBack(userId: string, extraCreditFraction: number): Promise<void>;
}

export const dripStore: DripStore = {
  async dueForActivity() { return unimplemented(); },
  async saveRelease() { return unimplemented(); },
  async stopReporting() { return unimplemented(); },
  async dueForEarnBack() { return unimplemented(); },
  async saveEarnBack() { return unimplemented(); },
};

function unimplemented(): never {
  throw new Error("lib/app-drip.ts is a placeholder: implement DripStore first (or do not enable the drip cron)");
}
