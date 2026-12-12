# tenkyu

JS/TS client for the Tenkyu hosted API. Node 18 or newer.

## Install

Not on npm yet, so `npm install tenkyu` does not work today (until the npm release, install from the source tree). The exact steps, tested from a fresh copy of this folder:

```bash
git clone https://github.com/tenkyuai/tenkyu && cd tenkyu/clients/js
npm install        # fetches TypeScript, once (the build needs it)
npm pack           # builds dist/ and writes tenkyu-0.1.0.tgz in this folder
cd /path/to/your/app && npm install /path/to/tenkyu/clients/js/tenkyu-0.1.0.tgz
```

Commit the `.tgz` into your repo (or keep it next to it) so your CI and your host install the same file. Depending on the folder instead (`"tenkyu": "file:../tenkyu/clients/js"`, as `examples/nextjs-route` does) also works once you ran `npm install && npm run build` there. After the npm release the install is `npm install tenkyu`.

Point it at a host: `new Tenkyu({ apiKey, baseUrl })`, or set `TENKYU_BASE_URL` (the client reads it when `baseUrl` is absent; the option wins). Without either it uses `https://api.tenkyu.dev`.

Zero dependencies, uses global `fetch` (Node 18+, edge runtimes). Server-side only: never ship your API key to a browser.

```ts
import { Tenkyu } from "tenkyu";

const tenkyu = new Tenkyu({ apiKey: process.env.TENKYU_API_KEY! });
const d = await tenkyu.check({ email, ip, device_id });
const credits = Math.round(GRANT * d.credit_fraction);
if (d.action === "block") { /* refuse or grant nothing */ }
await tenkyu.outcome(d.id, "farmer"); // later, once you know
await tenkyu.earnBack(requestId, "email_verified"); // review decisions: release the rest after your app verified the email
```

From an auth provider's webhook (Clerk `user.created`, a Supabase auth webhook) there is no visitor user agent or IP, so say so, or every signup gets the weak reason `no user agent sent`:

```ts
const d = await tenkyu.check({ email, request_id: `clerk_${userId}`, context: "server_webhook" });
```

**`context: "server_webhook"` is only for provider-to-server webhooks. Never send it on a route a visitor calls.** If a request carries an `ip` or `user_agent` together with it, Tenkyu ignores the context, scores a normal signup with every signal and answers `warnings: ["context_ignored_ip_or_ua_present"]` (`decision.warnings`): fix the route when you see it.

A request that Tenkyu could not answer (wrong `TENKYU_BASE_URL`, a firewall, an outage) does not break signup: `check()` returns a decision with `degraded: true` and a reduced grant, and logs one line a minute (`Tenkyu unreachable or failing (code) at https://host: ...`) so a wrong base URL is not silent. Check `decision.degraded` in your own code too, for example to alert.

While your account is in shadow mode (7 days from when the account was created, not from when you integrated; extend it in Settings), the decision has `shadow: true` with `would_action` and `would_credit_fraction` (what Tenkyu would have done); `action` is `allow` and `credit_fraction` is 1, so the code above works unchanged: grant by `credit_fraction` and log the would-be values to see what enforcement will do.

```ts
if (d.shadow) console.log("tenkyu shadow", d.id, d.would_action, d.would_credit_fraction); // ids and numbers only, no email
```

`shadow`, `would_action` and `would_credit_fraction` are optional on the `Decision` type. The client keeps each only if it has the right type (`shadow` is `true`, `would_action` is `allow|review|block`, `would_credit_fraction` is a number from 0 to 1), so a malformed one never reaches your code. Once shadow mode ends they are absent and `action` and `credit_fraction` are the real ones.

An empty or missing `apiKey` throws `TenkyuError` ("Tenkyu: apiKey is required (TENKYU_API_KEY is empty or not set)") from the constructor, before any request, so an empty `Bearer` header is never sent. That happens wherever you construct the client: if you build it at module load, a missing environment variable crashes the whole route module. Build it on first use instead, as [`examples/nextjs-route/lib-tenkyu.ts`](../../examples/nextjs-route/lib-tenkyu.ts) does.

Options: `apiKey` (non-empty; surrounding whitespace is trimmed), `baseUrl (default: the `TENKYU_BASE_URL` environment variable when set, else `https://api.tenkyu.dev`; must be `https`, plain `http` is accepted only for `localhost`, `127.0.0.1` and `[::1]`, otherwise the constructor throws: the bearer key must not travel in clear text), `timeoutMs` (1500, one overall deadline per call), `failOpen` (true), `failOpenCreditFraction` (0.25), `logger` (default `console`; only receives the key-rejected message below).

Behaviour:
- Network error, timeout, 5xx or a second 429 with `failOpen` on: `check()` resolves `{action: "allow", credit_fraction: 0.25, degraded: true, reasons: ["tenkyu unreachable"]}`, so signup never breaks.
- Tenkyu's own bad-key answer (status 401, a JSON content-type and exactly Tenkyu's error body `{"error":{"code":"unauthorized","message":"missing or invalid API key"}}`, compared as raw text: a gateway that echoes the farmer's user agent into its own JSON can write the `unauthorized` code into a parsed object, but not match the whole text) with `failOpen` on: logs `Tenkyu API key rejected: check TENKYU_API_KEY` through `logger.error` at most once per minute per client (never the key), and `check()` resolves the same small-grant degraded decision as an outage (`credit_fraction` 0.25, `degraded: true`, `reasons: ["tenkyu api key rejected"]`). A misconfigured key must not give every real user 0 credits, and the log line is how you find out. Watch for it after every deploy and key rotation. With `failOpen: false` it throws instead. `outcome()` and `usage()` always throw.
- Any other 401 or 403, a 401 whose body is not exactly Tenkyu's, and any 2xx whose content-type is not JSON or whose JSON is not a valid decision (missing `action`, `credit_fraction` not a finite number between 0 and 1): a gateway, WAF or captive portal in front of Tenkyu, which a farmer can trigger with an odd user agent or email (an HTML block page answered `200` is common). It always throws `TenkyuError` with `code: "refused"` and the message `Tenkyu call refused by something in between (status N)`, even with `failOpen` on. It is not blamed on the key and not failed open, because failing open would turn the block a farmer should get into a 25% grant. Catch it, log it (throttled) and grant nothing. A decision the server itself flags `degraded: true` is still capped (below). `isKeyRejected(err)` and `isRefusedInBetween(err)` tell the two apart.
- A 401 or 403 is never silent: Tenkyu's bad-key answer is logged (above) and any other one throws `refused`. Neither is swallowed.
- Any other 4xx (400 invalid request, 404) throws `TenkyuError` with `code` and `status`: that is a bug in your request, not an outage.
- 429: waits for `Retry-After` once and retries, but only if the wait fits in what is left of `timeoutMs`; otherwise it fails open at once. The first attempt, the wait and the retry share one deadline, so `check()` takes at most about `timeoutMs`.
- A 200 with `degraded: true` (the server answered from an empty in-memory engine, not a real score) has its `credit_fraction` capped at `failOpenCreditFraction`, like a local fallback.
- `outcome()`, `activity()` and `usage()` throw on failure; they never fail open. A 401 or 403 there is a mistake to fix, not to retry.

### Ginga only: slow credit release (drip)

On the Ginga plan (a running trial counts) a decision carries `drip: {now, held}`: give `GRANT * drip.now` at signup and the rest follows real use. Any other plan has no `drip`, `activity()` throws `code: "plan_required"` (403), and `grantFraction(d)` just returns `credit_fraction`, so this code is safe on every plan. Fractions are shares of your FULL grant.

```ts
import { Tenkyu, TenkyuError, grantFraction } from "tenkyu";

// 1. signup: grant now, keep the decision id (null when the decision was degraded: nothing can release it)
const d = await tenkyu.check({ email, ip, device_id, request_id: userId });
const granted = Math.round(GRANT * grantFraction(d)); // drip.now on Ginga (not in shadow mode), else credit_fraction
const dripping = d.drip !== undefined && !d.shadow && !d.degraded;
await db.save(userId, { granted, decisionId: dripping ? d.id : null, dripNow: dripping ? d.drip!.now : null, releasedTotal: 0 });

// 2. use: when your product spends credits, add to the user's running totals in your own database:
//    requests, distinct prompts, sessions, active minutes, credits spent. Never send prompt text.

// 3. release: once a day per user with a decisionId (a cron job, not the signup path)
try {
  const r = await tenkyu.activity({
    decision_id: u.decisionId, requests: u.requests, distinct_prompts: u.distinctPrompts, sessions: u.sessions,
    active_minutes: u.activeMinutes, credits_used: u.creditsSpent / GRANT, first_use_seconds: u.firstUseSeconds,
  });
  // Reconcile on released_total, so a lost response is made up on the next report.
  await db.save(userId, { releasedTotal: r.released_total, granted: Math.round(GRANT * Math.min(1, u.dripNow + r.released_total + u.earnBackExtra)) });
} catch (e) {
  if (e instanceof TenkyuError && e.code === "plan_required") await db.save(userId, { decisionId: null }); // not Ginga: stop
  else logger.warn("activity failed, retry on the next run", e); // network, 5xx, 429: the totals are cumulative, just report again
}

// 4. earn back: a review decision has d.earn_back.requires ("email" or "phone_or_card"). When YOUR app has verified it:
const e = await tenkyu.earnBack(userId, "email_verified"); // "phone_verified" / "card_verified" also need links: {phone} from your server
if (e.granted) await db.save(userId, { earnBackExtra: e.extra_credit_fraction, granted: u.granted + Math.round(GRANT * e.extra_credit_fraction) }); // once
```

`activity()` takes cumulative totals (a smaller total than before is a 400), is safe to repeat, and returns `release` (what this report released) and `released_total` (everything so far). Release is slow on purpose and follows real use; do not promise users a date. Tenkyu never calls you: you pull every release.

### Fail-open trade-off

A degraded decision still says `allow`, but it carries `failOpenCreditFraction` (default 0.25), not 1. If a full grant were the fail-open answer, anyone who can make Tenkyu slow, or who floods its rate limit, would get a free full grant on every sign-up (25 sign-ups with a 300-credit grant would be 7,500 credits). With 0.25 the same 25 get 1,875. The cost: an honest user who signs up during an outage gets a quarter grant. Find them with `decision.degraded` (or a null decision id) and top them up later if you like. Set `failOpenCreditFraction: 1` to restore the old behaviour, or `0` to grant nothing until scored. `degradedDecision(fraction?)` is exported for your own fallback paths.

Recipes:
- [Vercel + Next.js App Router](https://github.com/tenkyuai/tenkyu/tree/main/examples/vercel-nextjs): signup route, device cookie, server-only client.
- [Supabase Edge Function](https://github.com/tenkyuai/tenkyu/tree/main/examples/supabase-edge-function): check a signup from Supabase.

Build: `npm run build` (ESM + `.d.ts` in `dist/`). Test: `npm test`.

Publish (when you are ready; this repo has not published it): `npm test && npm pack --dry-run`, then `npm publish`. `prepublishOnly` rebuilds and re-runs the tests first.
