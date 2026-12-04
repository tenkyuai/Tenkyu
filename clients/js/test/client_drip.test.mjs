// Ginga drip: the decision carries `drip`, grantFraction() says what to grant now, activity() reports running totals.
import { test } from "node:test";
import assert from "node:assert/strict";
import { Tenkyu, TenkyuError, grantFraction, degradedDecision } from "../dist/index.js";

const KEY = "tk_test_SECRETSECRETSECRETSECRETSECRETSECRET123";
const DECISION = {
  id: "dec_1", action: "allow", score: 0.1, credit_fraction: 1, reasons: [], signals: [], network_match: false,
  credits_exhausted: false, mode: "live", drip: { now: 0.2, held: 0.8, release: "on_activity" },
};
const REPORT = { decision_id: "dec_1", requests: 3, distinct_prompts: 3, sessions: 1, active_minutes: 4, credits_used: 0.05, first_use_seconds: 60 };
const OK = { release: 0.2, released_total: 0.2, verdict: "ok", reasons: ["use looks like a person's"] };
const reply = (status, body, headers = {}) => new Response(typeof body === "string" ? body : JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } });
function fakeFetch(handler) {
  const calls = [];
  const fn = async (url, init) => { calls.push({ url, init }); return handler(calls.length, url, init); };
  fn.calls = calls;
  return fn;
}
const make = (f, extra = {}) => new Tenkyu({ apiKey: KEY, baseUrl: "https://x.test", fetch: f, ...extra });
const BAD_KEY = '{"error":{"code":"unauthorized","message":"missing or invalid API key"}}';

test("grantFraction: drip.now on a Ginga decision, credit_fraction everywhere else", async () => {
  assert.equal(grantFraction(await make(fakeFetch(() => reply(200, DECISION))).check({ ip: "1.2.3.4" })), 0.2);
  const { drip, ...noDrip } = DECISION;
  assert.equal(grantFraction(await make(fakeFetch(() => reply(200, noDrip))).check({ ip: "1.2.3.4" })), 1);
  // shadow mode: nothing is held yet, the grant stays the full credit_fraction
  const shadow = await make(fakeFetch(() => reply(200, { ...DECISION, shadow: true, would_action: "block", would_credit_fraction: 0 }))).check({ ip: "1.2.3.4" });
  assert.equal(grantFraction(shadow), 1);
  // a degraded (unscored) decision has no drip and is capped
  assert.equal(grantFraction(degradedDecision()), 0.25);
  // drip.now can never exceed credit_fraction
  assert.equal(grantFraction({ ...DECISION, credit_fraction: 0.25, drip: { now: 0.5, held: 0, release: "on_activity" } }), 0.25);
});

test("a malformed drip is dropped, never granted", async () => {
  for (const drip of [{ now: 5, held: 0, release: "on_activity" }, { now: "0.2", held: 0.8, release: "on_activity" }, { now: 0.2, held: 0.8 }, null, "x", { now: NaN, held: 0.8, release: "on_activity" }]) {
    const d = await make(fakeFetch(() => reply(200, JSON.stringify({ ...DECISION, drip })))).check({ ip: "1.2.3.4" });
    assert.equal(d.drip, undefined, JSON.stringify(drip));
    assert.equal(grantFraction(d), 1);
  }
});

test("activity() posts running totals to /v1/activity and returns the release", async () => {
  const f = fakeFetch(() => reply(200, OK));
  assert.deepEqual(await make(f).activity(REPORT), OK);
  assert.equal(f.calls[0].url, "https://x.test/v1/activity");
  assert.equal(f.calls[0].init.method, "POST");
  assert.deepEqual(JSON.parse(f.calls[0].init.body), REPORT);
  assert.equal(f.calls[0].init.headers.authorization, `Bearer ${KEY}`);
});

test("activity() never fails open: network error, 5xx and a malformed answer all throw", async () => {
  await assert.rejects(make(fakeFetch(() => { throw new Error("down"); })).activity(REPORT), (e) => e instanceof TenkyuError && e.code === "network_error");
  await assert.rejects(make(fakeFetch(() => reply(503, {}))).activity(REPORT), (e) => e instanceof TenkyuError && e.status === 503);
  for (const body of [{}, { ...OK, release: 7 }, { ...OK, verdict: "great" }, { ...OK, released_total: "0.2" }]) {
    await assert.rejects(make(fakeFetch(() => reply(200, body))).activity(REPORT), (e) => e instanceof TenkyuError && e.code === "refused", JSON.stringify(body));
  }
  await assert.rejects(make(fakeFetch(() => new Response("<html>x</html>", { status: 200, headers: { "content-type": "text/html" } }))).activity(REPORT), (e) => e.code === "refused");
});

test("activity() on another plan: 403 plan_required is its own code, so you can stop reporting", async () => {
  const f = fakeFetch(() => reply(403, { error: { code: "plan_required", message: "Usage reports are part of the Ginga plan." } }));
  await assert.rejects(make(f).activity(REPORT), (e) => e instanceof TenkyuError && e.code === "plan_required" && e.status === 403);
  assert.equal(f.calls.length, 1, "no retry");
  // check() never answers 403: a plan_required look-alike there is still 'refused', nothing is granted
  await assert.rejects(make(fakeFetch(() => reply(403, { error: { code: "plan_required", message: "x" } }))).check({ ip: "1.2.3.4" }), (e) => e.code === "refused");
});

test("activity() on 401/403: a bad key is logged loudly and throws; anything else from a gateway is 'refused'", async () => {
  const logged = [];
  const f = fakeFetch(() => new Response(BAD_KEY, { status: 401, headers: { "content-type": "application/json" } }));
  await assert.rejects(make(f, { logger: { error: (m) => logged.push(m) } }).activity(REPORT), (e) => e.code === "unauthorized" && e.status === 401);
  assert.deepEqual(logged, ["Tenkyu API key rejected: check TENKYU_API_KEY"]);
  for (const [status, body, type] of [[403, "<html>blocked</html>", "text/html"], [403, "{}", "application/json"], [401, "{}", "application/json"]]) {
    await assert.rejects(
      make(fakeFetch(() => new Response(body, { status, headers: { "content-type": type } })), { logger: { error() {} } }).activity(REPORT),
      (e) => e.code === "refused" && e.status === status, `${status} ${type}`,
    );
  }
});

test("the 401/403 contract of check(): Tenkyu's own bad key fails open small and loud; a 403 throws; failOpen:false throws both", async () => {
  const logged = [];
  const bad = () => new Response(BAD_KEY, { status: 401, headers: { "content-type": "application/json" } });
  const d = await make(fakeFetch(bad), { logger: { error: (m) => logged.push(m) } }).check({ ip: "1.2.3.4" });
  assert.equal(d.degraded, true); assert.equal(d.credit_fraction, 0.25); assert.equal(logged.length, 1);
  await assert.rejects(make(fakeFetch(bad), { failOpen: false, logger: { error() {} } }).check({ ip: "1.2.3.4" }), (e) => e.code === "unauthorized");
  for (const failOpen of [true, false]) {
    await assert.rejects(make(fakeFetch(() => reply(403, {})), { failOpen }).check({ ip: "1.2.3.4" }), (e) => e.code === "refused" && e.status === 403);
  }
});
