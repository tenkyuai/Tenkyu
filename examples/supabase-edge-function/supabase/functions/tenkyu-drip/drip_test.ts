// deno test --allow-env supabase/functions/tenkyu-drip/   No network: fetch and the database are fakes.
import assert from "node:assert/strict";
import { checkedBaseUrl, flushActivity, releaseEarnBacks, type Db, type DripConfig } from "./drip.ts";

const BAD_KEY = '{"error":{"code":"unauthorized","message":"missing or invalid API key"}}';
const json = (status: number, body: unknown) => new Response(typeof body === "string" ? body : JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const due = (n: number) => Array.from({ length: n }, (_, i) => ({
  user_id: `u${i + 1}`, decision_id: `dec_${i + 1}`, requests: 5, distinct_prompts: 4, sessions: 2, active_minutes: 7.5, credits_used: 0.04, first_use_seconds: 90,
  fingerprints: ["a".repeat(32)],
}));

function rig(opts: { activity?: unknown[]; earnBack?: unknown[]; answer: (url: string, body: Record<string, unknown>, n: number) => Response | Promise<Response> }) {
  const calls: { name: string; args?: Record<string, unknown> }[] = [];
  const posts: { url: string; body: Record<string, unknown>; auth: string | null }[] = [];
  const db: Db = {
    rpc(name, args) {
      calls.push({ name, args });
      const data = name === "tenkyu_activity_due" ? opts.activity ?? [] : name === "tenkyu_earn_back_due" ? opts.earnBack ?? [] : null;
      return Promise.resolve({ data, error: null });
    },
  };
  const logs: { level: string; args: unknown[] }[] = [];
  const log = { log: (...a: unknown[]) => logs.push({ level: "log", args: a }), warn: (...a: unknown[]) => logs.push({ level: "warn", args: a }), error: (...a: unknown[]) => logs.push({ level: "error", args: a }) };
  const fakeFetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body));
    posts.push({ url: String(input), body, auth: new Headers(init?.headers).get("authorization") });
    return await opts.answer(String(input), body, posts.length);
  }) as typeof fetch;
  const cfg: DripConfig = { db, fetch: fakeFetch, apiKey: "tk_test_x", baseUrl: "https://tenkyu.test", grant: 500, log };
  return { cfg, calls, posts, logs };
}
const applied = (calls: { name: string; args?: Record<string, unknown> }[]) => calls.filter((c) => c.name === "tenkyu_activity_apply");

Deno.test("activity: sends running totals with the bearer key, then adds released_total to the grant", async () => {
  const t = rig({ activity: due(1), answer: () => json(200, { release: 0.1, released_total: 0.1, verdict: "ok", reasons: [] }) });
  assert.deepEqual(await flushActivity(t.cfg), { sent: 1, skipped: 0, off: 0 });
  assert.equal(t.posts[0].url, "https://tenkyu.test/v1/activity");
  assert.equal(t.posts[0].auth, "Bearer tk_test_x");
  assert.deepEqual(t.posts[0].body, {
    decision_id: "dec_1", requests: 5, distinct_prompts: 4, sessions: 2, active_minutes: 7.5, credits_used: 0.04, first_use_seconds: 90,
    prompt_fingerprints: ["a".repeat(32)],
  });
  assert.deepEqual(applied(t.calls)[0].args, { p_user: "u1", p_released_total: 0.1, p_grant: 500, p_sent: ["a".repeat(32)] });
});

Deno.test("activity: no fingerprints means the field is left out", async () => {
  const rows = due(1).map((r) => ({ ...r, fingerprints: [] as string[] }));
  const t = rig({ activity: rows, answer: () => json(200, { release: 0, released_total: 0, verdict: "ok", reasons: [] }) });
  await flushActivity(t.cfg);
  assert.ok(!("prompt_fingerprints" in t.posts[0].body));
});

Deno.test("activity: timeout or network error skips the user (the totals are cumulative), nothing is applied", async () => {
  const t = rig({ activity: due(2), answer: () => { throw new DOMException("aborted", "TimeoutError"); } });
  assert.deepEqual(await flushActivity(t.cfg), { sent: 0, skipped: 2, off: 0 });
  assert.equal(applied(t.calls).length, 0);
});

Deno.test("activity: 403 plan_required, 404 and 'no held credits' turn reporting off for that user only", async () => {
  const answers = [
    json(403, { error: { code: "plan_required", message: "Usage reports are part of the Ginga plan." } }),
    json(404, { error: { code: "not_found", message: "no such decision" } }),
    json(400, { error: { code: "invalid_request", message: "this decision has no held credits" } }),
    json(200, { release: 0, released_total: 0, verdict: "ok", reasons: [] }),
  ];
  const t = rig({ activity: due(4), answer: (_u, _b, n) => answers[n - 1] });
  assert.deepEqual(await flushActivity(t.cfg), { sent: 1, skipped: 0, off: 3 });
  assert.deepEqual(t.calls.filter((c) => c.name === "tenkyu_activity_off").map((c) => c.args), [{ p_user: "u1" }, { p_user: "u2" }, { p_user: "u3" }]);
});

Deno.test("activity: a 403 or an HTML page from a gateway is NOT 'not Ginga': it is logged, skipped, and reporting stays on", async () => {
  for (const res of [json(403, {}), json(403, "<html>blocked</html>"), new Response("<html>x</html>", { status: 200, headers: { "content-type": "text/html" } }), json(200, { hello: 1 })]) {
    const t = rig({ activity: due(1), answer: () => res.clone() });
    const out = await flushActivity(t.cfg);
    assert.equal(out.off, 0); assert.equal(out.skipped, 1);
    assert.equal(t.calls.filter((c) => c.name === "tenkyu_activity_off").length, 0);
    assert.equal(applied(t.calls).length, 0);
  }
});

Deno.test("activity: Tenkyu's bad-key 401 is logged loudly and stops the run (the rest would fail the same way)", async () => {
  const t = rig({ activity: due(3), answer: () => new Response(BAD_KEY, { status: 401, headers: { "content-type": "application/json" } }) });
  const out = await flushActivity(t.cfg);
  assert.equal(out.stopped, "key_rejected"); assert.equal(t.posts.length, 1);
  assert.deepEqual(t.logs.filter((l) => l.level === "error").map((l) => l.args[0]), ["Tenkyu API key rejected: check TENKYU_API_KEY"]);
  // any other 401 body is a gateway: skipped, not blamed on the key
  const g = rig({ activity: due(2), answer: () => json(401, {}) });
  const o = await flushActivity(g.cfg);
  assert.equal(o.stopped, undefined); assert.equal(o.skipped, 2); assert.equal(g.posts.length, 2);
});

Deno.test("activity: 429 stops the run, 5xx skips the user", async () => {
  const limited = rig({ activity: due(3), answer: () => json(429, { error: { code: "rate_limited", message: "x" } }) });
  assert.equal((await flushActivity(limited.cfg)).stopped, "rate_limited"); assert.equal(limited.posts.length, 1);
  const down = rig({ activity: due(2), answer: () => json(503, { error: { code: "server_error", message: "x" } }) });
  assert.deepEqual(await flushActivity(down.cfg), { sent: 0, skipped: 2, off: 0 });
});

Deno.test("activity: a database error throws (the next run starts again)", async () => {
  const t = rig({ answer: () => json(200, {}) });
  t.cfg.db = { rpc: () => Promise.resolve({ data: null, error: { message: "boom" } }) };
  await assert.rejects(flushActivity(t.cfg), /tenkyu_activity_due failed/);
});

const requestId = (id: string) => Promise.resolve(`req-${id}`);

Deno.test("earn-back: sends email_verified with the signup's request id and grants extra_credit_fraction once", async () => {
  const t = rig({ earnBack: [{ user_id: "u1" }], answer: () => json(200, { extra_credit_fraction: 0.2, granted: true, reason: "ok" }) });
  assert.deepEqual(await releaseEarnBacks(t.cfg, requestId), { sent: 1, skipped: 0, off: 0 });
  assert.equal(t.posts[0].url, "https://tenkyu.test/v1/earn-back");
  assert.deepEqual(t.posts[0].body, { request_id: "req-u1", proof: "email_verified" });
  assert.deepEqual(t.calls.find((c) => c.name === "tenkyu_earn_back_apply")?.args, { p_user: "u1", p_extra: 0.2, p_grant: 500 });
});

Deno.test("earn-back: granted:false (needs a phone or card, already released) is final: marked done with 0 extra", async () => {
  const t = rig({ earnBack: [{ user_id: "u1" }], answer: () => json(200, { extra_credit_fraction: 0, granted: false, reason: "already_released" }) });
  await releaseEarnBacks(t.cfg, requestId);
  assert.deepEqual(t.calls.find((c) => c.name === "tenkyu_earn_back_apply")?.args, { p_user: "u1", p_extra: 0, p_grant: 500 });
});

Deno.test("earn-back: errors are retried on the next run (nothing is marked done), a bad key stops the run", async () => {
  const err = rig({ earnBack: [{ user_id: "u1" }, { user_id: "u2" }], answer: () => json(503, {}) });
  assert.deepEqual(await releaseEarnBacks(err.cfg, requestId), { sent: 0, skipped: 2, off: 0 });
  assert.equal(err.calls.filter((c) => c.name === "tenkyu_earn_back_apply").length, 0);
  const html = rig({ earnBack: [{ user_id: "u1" }], answer: () => new Response("<html></html>", { status: 200, headers: { "content-type": "text/html" } }) });
  assert.equal((await releaseEarnBacks(html.cfg, requestId)).skipped, 1);
  const bad = rig({ earnBack: [{ user_id: "u1" }, { user_id: "u2" }], answer: () => new Response(BAD_KEY, { status: 401, headers: { "content-type": "application/json" } }) });
  assert.equal((await releaseEarnBacks(bad.cfg, requestId)).stopped, "key_rejected"); assert.equal(bad.posts.length, 1);
});

Deno.test("the key only travels over https (http for localhost)", () => {
  assert.equal(checkedBaseUrl("https://api.tenkyu.dev/"), "https://api.tenkyu.dev");
  assert.equal(checkedBaseUrl("http://localhost:8080"), "http://localhost:8080");
  assert.throws(() => checkedBaseUrl("http://api.tenkyu.dev"));
});
