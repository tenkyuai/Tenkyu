// Ginga drip for the Supabase recipe: report usage to /v1/activity, release held credit, handle earn-back.
// Logic only (index.ts wires the real clients; the tests wire fakes). Mirrors flush_activity in hosted/examples/ginga-fastapi/app.py.
// Needs sql/drip.sql. Fractions are shares of your FULL grant.

export interface Db {
  rpc(name: string, args?: Record<string, unknown>): PromiseLike<{ data: unknown; error: { message: string } | null }>;
}
export interface DripConfig {
  db: Db;
  fetch: typeof fetch;
  apiKey: string;
  /** https only (http for localhost): the bearer key must not travel in clear text. */
  baseUrl: string;
  /** Your full free grant in credits (the same GRANT as tenkyu-signup). */
  grant: number;
  log?: Pick<Console, "log" | "warn" | "error">;
  /** Off the signup path, so a normal timeout. Default 5000 ms. */
  timeoutMs?: number;
}
export interface RunResult { sent: number; skipped: number; off: number; stopped?: "key_rejected" | "rate_limited" }

interface Due {
  user_id: string; decision_id: string; requests: number; distinct_prompts: number; sessions: number;
  active_minutes: number; credits_used: number; first_use_seconds: number; fingerprints: string[] | null;
}

const KEY_MESSAGE = "Tenkyu API key rejected: check TENKYU_API_KEY";
const BAD_KEY_BODY = '{"error":{"code":"unauthorized","message":"missing or invalid API key"}}';

export function checkedBaseUrl(raw: string): string {
  const url = new URL(raw);
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (url.protocol !== "https:" && !(url.protocol === "http:" && local)) throw new Error("TENKYU_BASE_URL must be https (http only for localhost)");
  return url.origin;
}

async function post(cfg: DripConfig, path: string, body: unknown): Promise<{ status: number; text: string; json: unknown; isJson: boolean }> {
  const res = await cfg.fetch(checkedBaseUrl(cfg.baseUrl) + path, {
    method: "POST",
    headers: { authorization: `Bearer ${cfg.apiKey}`, "content-type": "application/json" },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(cfg.timeoutMs ?? 5000), // one deadline: connect, send and read
  });
  const text = await res.text();
  let json: unknown = null;
  try { json = JSON.parse(text); } catch { /* an HTML page from a gateway */ }
  return { status: res.status, text, json, isJson: /^\s*application\/(?:[\w.+-]+\+)?json\s*(?:;|$)/i.test(res.headers.get("content-type") ?? "") };
}

const fraction = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1;
const asRows = <T>(data: unknown): T[] => (Array.isArray(data) ? (data as T[]) : []);

/** Send each due user's running totals (at most once a day each) and add what Tenkyu releases to `credits.granted`. */
export async function flushActivity(cfg: DripConfig): Promise<RunResult> {
  const log = cfg.log ?? console;
  const out: RunResult = { sent: 0, skipped: 0, off: 0 };
  const due = await cfg.db.rpc("tenkyu_activity_due", { p_grant: cfg.grant });
  if (due.error) throw new Error(`tenkyu_activity_due failed: ${due.error.message}`);
  for (const u of asRows<Due>(due.data)) {
    const fps = u.fingerprints ?? [];
    let r;
    try {
      r = await post(cfg, "/v1/activity", {
        decision_id: u.decision_id, requests: u.requests, distinct_prompts: u.distinct_prompts, sessions: u.sessions,
        active_minutes: Number(u.active_minutes), credits_used: Number(u.credits_used), first_use_seconds: u.first_use_seconds,
        ...(fps.length ? { prompt_fingerprints: fps } : {}),
      });
    } catch {
      out.skipped++; // timeout or network error: the totals are cumulative, the next run reports again
      continue;
    }
    if (r.status === 200) {
      const released = (r.json as { released_total?: unknown } | null)?.released_total;
      if (!r.isJson || !fraction(released)) { out.skipped++; log.error("tenkyu activity answer is not Tenkyu's JSON (gateway?)", { status: r.status }); continue; }
      const applied = await cfg.db.rpc("tenkyu_activity_apply", { p_user: u.user_id, p_released_total: released, p_grant: cfg.grant, p_sent: fps });
      if (applied.error) { out.skipped++; log.error("tenkyu_activity_apply failed", { user_id: u.user_id, message: applied.error.message }); continue; }
      out.sent++;
    } else if (r.status === 401 && r.isJson && r.text.trim() === BAD_KEY_BODY) {
      log.error(KEY_MESSAGE); // loud, and stop: every call of this run would fail the same way
      return { ...out, stopped: "key_rejected" };
    } else if (r.status === 429) {
      log.warn("tenkyu activity rate limited: stopping this run, the rest follows on the next one");
      return { ...out, stopped: "rate_limited" };
    } else if (r.isJson && ((r.status === 403 && (r.json as { error?: { code?: string } })?.error?.code === "plan_required") || r.status === 404 ||
      (r.status === 400 && /no held credits/.test(r.text)))) {
      // Not Ginga (any more), unknown decision, or nothing is held: stop reporting for this user.
      await cfg.db.rpc("tenkyu_activity_off", { p_user: u.user_id });
      out.off++;
    } else {
      log.warn("tenkyu activity answered an error", { status: r.status });
      out.skipped++;
    }
  }
  return out;
}

/** For review sign-ups whose email is confirmed: release the rest through /v1/earn-back, once, and grant `extra_credit_fraction`. */
export async function releaseEarnBacks(cfg: DripConfig, requestIdForUser: (userId: string) => Promise<string>): Promise<RunResult> {
  const log = cfg.log ?? console;
  const out: RunResult = { sent: 0, skipped: 0, off: 0 };
  const due = await cfg.db.rpc("tenkyu_earn_back_due");
  if (due.error) throw new Error(`tenkyu_earn_back_due failed: ${due.error.message}`);
  for (const row of asRows<{ user_id: string }>(due.data)) {
    let r;
    try {
      // Same request_id that tenkyu-signup sent to /v1/check. The email was confirmed by Supabase, not taken from the browser.
      r = await post(cfg, "/v1/earn-back", { request_id: await requestIdForUser(row.user_id), proof: "email_verified" });
    } catch {
      out.skipped++;
      continue;
    }
    const a = r.json as { granted?: unknown; extra_credit_fraction?: unknown } | null;
    if (r.status === 200 && r.isJson && typeof a?.granted === "boolean" && fraction(a.extra_credit_fraction)) {
      // granted:false (it needed a phone or card, or the usage proof already paid) is final too: mark it done with 0.
      const applied = await cfg.db.rpc("tenkyu_earn_back_apply", { p_user: row.user_id, p_extra: a.granted ? a.extra_credit_fraction : 0, p_grant: cfg.grant });
      if (applied.error) { out.skipped++; log.error("tenkyu_earn_back_apply failed", { user_id: row.user_id, message: applied.error.message }); continue; }
      out.sent++;
    } else if (r.status === 401 && r.isJson && r.text.trim() === BAD_KEY_BODY) {
      log.error(KEY_MESSAGE);
      return { ...out, stopped: "key_rejected" };
    } else if (r.status === 429) {
      return { ...out, stopped: "rate_limited" };
    } else {
      log.warn("tenkyu earn-back answered an error, will retry on the next run", { status: r.status });
      out.skipped++;
    }
  }
  return out;
}
