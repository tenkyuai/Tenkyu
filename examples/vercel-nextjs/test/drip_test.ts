// Ginga drip: the signup grants drip.now and stores what lib/drip.ts needs; runDrip reports and releases. No network.
//   deno test --allow-env --import-map=test/import_map.json --unstable-sloppy-imports test/drip_test.ts
import assert from "node:assert/strict";
import { Tenkyu } from "tenkyu";
import { NextRequest } from "next/server";
import { createSignupHandler } from "../lib/signup";
import { createSupabaseAdapter, type SupabaseAdminClient } from "../lib/supabase-auth";
import { runDrip } from "../lib/drip";
import { requestIdForUser } from "../lib/guards";
import type { CreditGrant } from "../lib/app-auth";
import type { DripStore, DueUsage } from "../lib/app-drip";

const GRANT = 500;
const JSON_HEADERS = { "content-type": "application/json" };
const BASE = { id: "dec_abc", action: "allow", score: 0.1, credit_fraction: 1, reasons: [], signals: [], network_match: false, credits_exhausted: false, mode: "live" };
const DRIP = { now: 0.2, held: 0.8, release: "on_activity" };
const BAD_KEY = '{"error":{"code":"unauthorized","message":"missing or invalid API key"}}';
const json = (status: number, body: unknown) => new Response(typeof body === "string" ? body : JSON.stringify(body), { status, headers: JSON_HEADERS });
const quiet = { log() {}, warn() {}, error() {} };

function client(answer: (url: string, body: Record<string, unknown>, n: number) => Response | Promise<Response>, posts: { url: string; body: Record<string, unknown> }[] = []) {
  return new Tenkyu({
    apiKey: "tk_test_x", baseUrl: "https://tenkyu.test", timeoutMs: 200, logger: { error() {} },
    fetch: (async (url: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body));
      posts.push({ url, body });
      return await answer(url, body, posts.length);
    }) as unknown as typeof fetch,
  });
}

async function signUp(answer: Record<string, unknown>) {
  const grants: CreditGrant[] = [];
  const POST = createSignupHandler({
    tenkyu: () => client(() => json(200, { ...BASE, ...answer })),
    createUser: () => Promise.resolve({ ok: true, userId: "u1" } as const),
    grantCredits: (g) => { grants.push(g); return Promise.resolve(); },
    verifiedLinks: () => Promise.resolve(undefined),
    grant: GRANT, failOpenCreditFraction: 0.25, now: () => 0, log: quiet,
  });
  const res = await POST(new NextRequest("https://app.example.com/api/signup", {
    method: "POST",
    headers: { ...JSON_HEADERS, "user-agent": "TestUA/1.0", "x-real-ip": "203.0.113.7", cookie: "tk_did=0b6f1f2e-4c1d-4a55-9a0e-1f2d3c4b5a69" },
    body: JSON.stringify({ email: "maya@gmail.com", password: "correct horse battery" }),
  }));
  assert.equal(await res.text(), '{"ok":true}', "the drip never reaches the browser");
  return grants;
}
const pick = (g: CreditGrant) => ({ credits: g.credits, id: g.tenkyuDecisionId, dripNow: g.dripNow, earnBackRequires: g.earnBackRequires });

Deno.test("signup on Ginga: credits = GRANT x drip.now, decision id and dripNow stored, the browser sees nothing", async () => {
  assert.deepEqual((await signUp({ drip: DRIP })).map(pick), [{ credits: 100, id: "dec_abc", dripNow: 0.2, earnBackRequires: undefined }]);
  const review = await signUp({ action: "review", credit_fraction: 0.25, drip: { now: 0.05, held: 0.2, release: "on_activity" }, earn_back: { requires: "email", reason: "x" } });
  assert.deepEqual(review.map(pick), [{ credits: 25, id: "dec_abc", dripNow: 0.05, earnBackRequires: "email" }]);
});

Deno.test("signup on any other plan, in shadow mode, or degraded: credit_fraction, no dripNow (nothing could ever release it)", async () => {
  assert.deepEqual((await signUp({})).map(pick), [{ credits: 500, id: "dec_abc", dripNow: undefined, earnBackRequires: undefined }]);
  assert.deepEqual((await signUp({ shadow: true, would_action: "block", would_credit_fraction: 0, drip: DRIP })).map(pick), [{ credits: 500, id: "dec_abc", dripNow: undefined, earnBackRequires: undefined }]);
  assert.deepEqual((await signUp({ degraded: true, drip: DRIP })).map(pick), [{ credits: 125, id: null, dripNow: undefined, earnBackRequires: undefined }]);
  assert.deepEqual((await signUp({ drip: { now: 9, held: 0, release: "on_activity" } })).map(pick), [{ credits: 500, id: "dec_abc", dripNow: undefined, earnBackRequires: undefined }]);
});

Deno.test("the Supabase adapter writes drip_now and earn_back_requires only when there is a drip", async () => {
  const rows: Record<string, unknown>[] = [];
  const admin: SupabaseAdminClient = { from: () => ({ insert: (row) => { rows.push(row); return Promise.resolve({ error: null }); } }) };
  const adapter = createSupabaseAdapter({ auth: { auth: { signUp: () => Promise.reject(new Error("unused")) } }, admin });
  const base = { userId: "u1", credits: 100, tenkyuDecisionId: "dec_abc", needsReview: false, blocked: false };
  await adapter.grantCredits(base);
  await adapter.grantCredits({ ...base, dripNow: 0.2, earnBackRequires: "email" });
  assert.deepEqual(rows, [
    { user_id: "u1", granted: 100, decision_id: "dec_abc" },
    { user_id: "u1", granted: 100, decision_id: "dec_abc", drip_now: 0.2, earn_back_requires: "email" },
  ]);
});

// ---------- runDrip ----------

const REPORT = (n: number) => ({ decision_id: `dec_${n}`, requests: 5, distinct_prompts: 4, sessions: 2, active_minutes: 7.5, credits_used: 0.04, first_use_seconds: 90 });
function fakeStore(due: number, earn: number) {
  const saved: string[] = [];
  const stopped: string[] = [];
  const store: DripStore = {
    dueForActivity: () => Promise.resolve(Array.from({ length: due }, (_, i): DueUsage => ({ userId: `u${i + 1}`, report: REPORT(i + 1), dripNow: 0.2, earnBackExtra: 0 }))),
    saveRelease: (u, total) => { saved.push(`${u}:${total}`); return Promise.resolve(); },
    stopReporting: (u) => { stopped.push(u); return Promise.resolve(); },
    dueForEarnBack: () => Promise.resolve(Array.from({ length: earn }, (_, i) => ({ userId: `e${i + 1}` }))),
    saveEarnBack: (u, extra) => { saved.push(`${u}:earn:${extra}`); return Promise.resolve(); },
  };
  return { store, saved, stopped };
}
const OK = { release: 0.1, released_total: 0.1, verdict: "ok", reasons: [] };

Deno.test("runDrip: reports running totals to /v1/activity and saves released_total", async () => {
  const posts: { url: string; body: Record<string, unknown> }[] = [];
  const s = fakeStore(2, 0);
  const out = await runDrip({ tenkyu: client(() => json(200, OK), posts), store: s.store, log: quiet });
  assert.deepEqual(out, { reported: 2, skipped: 0, stopped: 0, earnBacks: 0 });
  assert.equal(posts[0].url, "https://tenkyu.test/v1/activity");
  assert.deepEqual(posts[0].body, REPORT(1));
  assert.deepEqual(s.saved, ["u1:0.1", "u2:0.1"]);
});

Deno.test("runDrip: 403 plan_required, 404 and 'no held credits' stop reporting for that user only", async () => {
  const answers = [
    json(403, { error: { code: "plan_required", message: "Usage reports are part of the Ginga plan." } }),
    json(404, { error: { code: "not_found", message: "no such decision" } }),
    json(400, { error: { code: "invalid_request", message: "this decision has no held credits" } }),
    json(200, OK),
  ];
  const s = fakeStore(4, 0);
  const out = await runDrip({ tenkyu: client((_u, _b, n) => answers[n - 1]!), store: s.store, log: quiet });
  assert.deepEqual(out, { reported: 1, skipped: 0, stopped: 3, earnBacks: 0 });
  assert.deepEqual(s.stopped, ["u1", "u2", "u3"]);
});

Deno.test("runDrip: a gateway's 403, an HTML page, a 5xx and a network error skip the user: never 'not Ginga', nothing saved", async () => {
  const answers: (() => Response)[] = [
    () => json(403, {}), () => json(403, "<html>blocked</html>"),
    () => new Response("<html>x</html>", { status: 200, headers: { "content-type": "text/html" } }), () => json(503, {}),
    () => { throw new Error("down"); },
  ];
  const s = fakeStore(5, 0);
  const out = await runDrip({ tenkyu: client((_u, _b, n) => answers[n - 1]!()), store: s.store, log: quiet });
  assert.deepEqual(out, { reported: 0, skipped: 5, stopped: 0, earnBacks: 0 });
  assert.deepEqual(s.saved, []); assert.deepEqual(s.stopped, []);
});

Deno.test("runDrip: Tenkyu's bad-key 401 and a 429 end the run early (the rest is retried next run)", async () => {
  const posts: unknown[] = [];
  const bad = await runDrip({ tenkyu: client(() => new Response(BAD_KEY, { status: 401, headers: JSON_HEADERS }), posts as never), store: fakeStore(3, 1).store, log: quiet });
  assert.equal(bad.aborted, "key_rejected"); assert.equal(posts.length, 1);
  const limited = await runDrip({ tenkyu: client(() => json(429, { error: { code: "rate_limited", message: "x" } })), store: fakeStore(3, 1).store, log: quiet });
  assert.equal(limited.aborted, "rate_limited");
  // any other 401 body is a gateway: skipped, not blamed on the key
  const gateway = await runDrip({ tenkyu: client(() => json(401, {})), store: fakeStore(2, 0).store, log: quiet });
  assert.deepEqual(gateway, { reported: 0, skipped: 2, stopped: 0, earnBacks: 0 });
});

Deno.test("runDrip earn-back: email_verified with the signup's request id; granted adds extra_credit_fraction, granted:false is final with 0", async () => {
  const posts: { url: string; body: Record<string, unknown> }[] = [];
  const answers = [json(200, { extra_credit_fraction: 0.2, granted: true, reason: "ok" }), json(200, { extra_credit_fraction: 0, granted: false, reason: "already_released" })];
  const s = fakeStore(0, 2);
  const out = await runDrip({ tenkyu: client((_u, _b, n) => answers[n - 1]!, posts), store: s.store, log: quiet });
  assert.deepEqual(out, { reported: 0, skipped: 0, stopped: 0, earnBacks: 2 });
  assert.equal(posts[0].url, "https://tenkyu.test/v1/earn-back");
  assert.deepEqual(posts[0].body, { request_id: await requestIdForUser("e1"), proof: "email_verified" });
  assert.deepEqual(s.saved, ["e1:earn:0.2", "e2:earn:0"]);
});

Deno.test("runDrip earn-back: an error is retried next run (nothing saved)", async () => {
  const s = fakeStore(0, 2);
  const out = await runDrip({ tenkyu: client(() => json(503, {})), store: s.store, log: quiet });
  assert.deepEqual(out, { reported: 0, skipped: 2, stopped: 0, earnBacks: 0 });
  assert.deepEqual(s.saved, []);
});

Deno.test("runDrip earn-back: requestIdFor overrides the request id (a Clerk webhook uses clerk_<user id>)", async () => {
  const posts: { url: string; body: Record<string, unknown> }[] = [];
  const s = fakeStore(0, 1);
  await runDrip({ tenkyu: client(() => json(200, { extra_credit_fraction: 0.2, granted: true, reason: "ok" }), posts), store: s.store, log: quiet, requestIdFor: (id) => Promise.resolve(`clerk_${id}`) });
  assert.deepEqual(posts[0].body, { request_id: "clerk_e1", proof: "email_verified" });
});
