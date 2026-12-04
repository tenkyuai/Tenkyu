import { TenkyuError } from "tenkyu";
import type { Tenkyu } from "tenkyu";
import type { DripStore } from "./app-drip";
import { requestIdForUser } from "./guards";

// Ginga plan only: report use to /v1/activity, release held credit, handle earn_back. Run it from a cron
// (app/api/cron/tenkyu-drip/route.ts), not on the signup path. Same logic as flush_activity in hosted/examples/ginga-fastapi/app.py.

export interface DripResult {
  reported: number;
  skipped: number;
  stopped: number;
  earnBacks: number;
  /** The run ended early: Tenkyu's bad-key 401 (already logged by the client), or its rate limit. The next run starts again. */
  aborted?: "key_rejected" | "rate_limited";
}

export interface DripDeps {
  tenkyu: Pick<Tenkyu, "activity" | "earnBack">;
  store: DripStore;
  log?: { warn(...a: unknown[]): void; error(...a: unknown[]): void };
  /** The `request_id` the signup sent to /v1/check. Default: `lib/guards.ts` `requestIdForUser` (Clerk webhook: `` `clerk_${userId}` ``). */
  requestIdFor?: (userId: string) => Promise<string>;
}

export async function runDrip({ tenkyu, store, log = console, requestIdFor = requestIdForUser }: DripDeps): Promise<DripResult> {
  const out: DripResult = { reported: 0, skipped: 0, stopped: 0, earnBacks: 0 };

  for (const u of await store.dueForActivity()) {
    try {
      const r = await tenkyu.activity(u.report); // running totals: a failed run loses nothing, the next one reports again
      await store.saveRelease(u.userId, r.released_total); // reconcile on released_total, so a lost response is made up here
      out.reported++;
    } catch (err) {
      const stop = classify(err);
      if (stop === "off") { await store.stopReporting(u.userId); out.stopped++; }
      else if (stop !== "skip") return { ...out, aborted: stop };
      else { out.skipped++; log.warn("tenkyu activity skipped, retried on the next run:", describe(err)); }
    }
  }

  for (const u of await store.dueForEarnBack()) {
    try {
      // The same request_id the signup sent to /v1/check. Your app confirmed the email; it is never a browser's claim.
      const r = await tenkyu.earnBack(await requestIdFor(u.userId), "email_verified");
      await store.saveEarnBack(u.userId, r.granted ? r.extra_credit_fraction : 0);
      out.earnBacks++;
    } catch (err) {
      const stop = classify(err);
      if (stop === "key_rejected" || stop === "rate_limited") return { ...out, aborted: stop };
      out.skipped++;
      log.warn("tenkyu earn-back skipped, retried on the next run:", describe(err));
    }
  }
  return out;
}

/**
 * off: stop reporting for this user (not Ginga, unknown decision, nothing held). key_rejected / rate_limited: stop the run.
 * skip: anything else (network, timeout, 5xx, a gateway's 403 or HTML page): try again next run. A gateway answer is never "not Ginga".
 */
function classify(err: unknown): "off" | "key_rejected" | "rate_limited" | "skip" {
  if (!(err instanceof TenkyuError)) return "skip";
  if (err.code === "plan_required") return "off";
  if (err.code === "unauthorized" && err.status === 401) return "key_rejected";
  if (err.status === 429) return "rate_limited";
  if (err.status === 404 || (err.status === 400 && /no held credits/i.test(err.message))) return "off";
  return "skip";
}

function describe(err: unknown): string {
  return err instanceof TenkyuError ? `${err.code} (${err.status})` : "unexpected error"; // never the message: it can carry request details
}
