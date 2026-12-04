// Ginga drip at sign-up: grant drip.now, store the decision id and what tenkyu-drip needs. No network.
import assert from "node:assert/strict";
import { createHandler, type AdminClient, type AuthClient, type Config, type CreditRow } from "./handler.ts";

const ORIGIN = "https://app.example.com";
const config: Config = {
  tenkyuApiKey: "tk_test_x", tenkyuUrl: "https://tenkyu.test", timeoutMs: 100, grant: 500,
  allowedOrigin: ORIGIN, trustedProxyHops: 1, clientIpHeader: "", debugIpHeaders: false,
};
const BASE = {
  id: "dec_abc", action: "allow", score: 0.1, credit_fraction: 1, reasons: [], signals: [], network_match: false, credits_exhausted: false, mode: "live",
};

async function signUpWith(answer: Record<string, unknown>) {
  const credits: CreditRow[] = [];
  const authClient: AuthClient = { auth: { signUp: () => Promise.resolve({ data: { user: { id: "user-1", identities: [{}] } }, error: null }) } };
  const adminClient: AdminClient = { from: () => ({ insert: (row) => { credits.push(row); return Promise.resolve({ error: null }); } }) };
  const quiet = { log() {}, warn() {}, error() {} };
  const handler = createHandler({
    config, authClient, adminClient, log: quiet, waitUntil: undefined, allowInlineScoring: true,
    fetch: (() => Promise.resolve(new Response(JSON.stringify({ ...BASE, ...answer }), { status: 200, headers: { "content-type": "application/json" } }))) as typeof fetch,
  });
  const res = await handler(new Request("https://x.supabase.co/functions/v1/tenkyu-signup", {
    method: "POST",
    headers: { "content-type": "application/json", origin: ORIGIN, "user-agent": "TestUA/1.0", "x-forwarded-for": "9.9.9.9, 203.0.113.7" },
    body: JSON.stringify({ email: "maya@gmail.com", password: "correct horse", device_id: "0b6f1f2e-4c1d-4a55-9a0e-1f2d3c4b5a69" }),
  }));
  assert.equal(res.status, 200);
  assert.equal(await res.text(), '{"ok":true}', "the drip never reaches the browser");
  return credits;
}
const DRIP = { now: 0.2, held: 0.8, release: "on_activity" };

Deno.test("Ginga allow: grants GRANT x drip.now (100 of 500), keeps the decision id and drip_now", async () => {
  assert.deepEqual(await signUpWith({ drip: DRIP }), [{ user_id: "user-1", granted: 100, decision_id: "dec_abc", drip_now: 0.2 }]);
});

Deno.test("Ginga review: drip.now of the review share, and the earn-back requirement is stored for the release job", async () => {
  const rows = await signUpWith({ action: "review", credit_fraction: 0.25, drip: { now: 0.05, held: 0.2, release: "on_activity" }, earn_back: { requires: "email", reason: "x" } });
  assert.deepEqual(rows, [{ user_id: "user-1", granted: 25, decision_id: "dec_abc", drip_now: 0.05, earn_back_requires: "email" }]);
});

Deno.test("other plans: no drip, the row has no drip columns (a project without sql/drip.sql is untouched)", async () => {
  assert.deepEqual(await signUpWith({}), [{ user_id: "user-1", granted: 500, decision_id: "dec_abc" }]);
  assert.deepEqual(await signUpWith({ action: "review", credit_fraction: 0.25, earn_back: { requires: "email", reason: "x" } }), [{ user_id: "user-1", granted: 125, decision_id: "dec_abc" }]);
});

Deno.test("shadow mode and a degraded decision ignore the drip: the grant stays credit_fraction and nothing can be released", async () => {
  const shadow = await signUpWith({ shadow: true, would_action: "block", would_credit_fraction: 0, drip: DRIP });
  assert.deepEqual(shadow, [{ user_id: "user-1", granted: 500, decision_id: "dec_abc" }]);
  const degraded = await signUpWith({ degraded: true, drip: DRIP });
  assert.deepEqual(degraded, [{ user_id: "user-1", granted: 125, decision_id: null }]);
});

Deno.test("a malformed drip is dropped: now outside 0..1, not a number, wrong release, or larger than credit_fraction", async () => {
  for (const drip of [{ now: 7, held: 0, release: "on_activity" }, { now: "0.2", held: 0.8, release: "on_activity" }, { now: 0.2, held: 0.8, release: "now" }, null, "x"]) {
    assert.deepEqual(await signUpWith({ drip }), [{ user_id: "user-1", granted: 500, decision_id: "dec_abc" }], JSON.stringify(drip));
  }
  const capped = await signUpWith({ action: "review", credit_fraction: 0.25, drip: { now: 0.5, held: 0, release: "on_activity" } });
  assert.equal(capped[0].granted, 125, "never above credit_fraction");
});
