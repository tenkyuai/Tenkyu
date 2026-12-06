// Supabase Edge Function: Ginga drip. Run it every hour from pg_cron / Supabase Cron (see the recipe README). Logic is in drip.ts.
// Deploy WITHOUT the JWT check (`supabase functions deploy tenkyu-drip --no-verify-jwt`): it is protected by DRIP_TOKEN instead.
import { createClient } from "npm:@supabase/supabase-js@2";
import { flushActivity, releaseEarnBacks, type Db } from "./drip.ts";

const token = Deno.env.get("DRIP_TOKEN") ?? "";
const apiKey = Deno.env.get("TENKYU_API_KEY") ?? "";
const grantRaw = Number(Deno.env.get("GRANT") ?? "300");
const grant = Number.isFinite(grantRaw) && grantRaw > 0 ? grantRaw : 300;
const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
  auth: { persistSession: false, autoRefreshToken: false },
}) as unknown as Db;

/** Same request id tenkyu-signup sent to /v1/check (guards.ts requestIdForUser). */
async function requestIdForUser(userId: string): Promise<string> {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`tenkyu-signup:${userId}`)));
  return Array.from(digest, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** Constant-time compare, so the token cannot be guessed byte by byte. */
function same(a: string, b: string): boolean {
  const x = new TextEncoder().encode(a), y = new TextEncoder().encode(b);
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}

Deno.serve(async (req) => {
  // No token set, or a wrong one: the same 401, so nobody can tell whether the door exists.
  if (req.method !== "POST" || token === "" || !same(req.headers.get("authorization") ?? "", `Bearer ${token}`)) {
    return new Response(JSON.stringify({ error: "unauthorized" }), { status: 401, headers: { "content-type": "application/json" } });
  }
  if (apiKey === "") {
    console.error("TENKYU_API_KEY is not set: nothing is reported or released");
    return new Response(JSON.stringify({ error: "not_configured" }), { status: 503, headers: { "content-type": "application/json" } });
  }
  const cfg = { db, fetch, apiKey, baseUrl: Deno.env.get("TENKYU_BASE_URL") ?? Deno.env.get("TENKYU_URL") ?? "https://api.tenkyu.dev", grant };
  try {
    const activity = await flushActivity(cfg);
    const earnBack = await releaseEarnBacks(cfg, requestIdForUser);
    return new Response(JSON.stringify({ activity, earnBack }), { headers: { "content-type": "application/json" } });
  } catch (err) {
    console.error("tenkyu-drip failed", err instanceof Error ? err.message : "error"); // the next run starts again: totals are cumulative
    return new Response(JSON.stringify({ error: "server_error" }), { status: 500, headers: { "content-type": "application/json" } });
  }
});
