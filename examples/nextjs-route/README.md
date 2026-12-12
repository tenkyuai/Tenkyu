# Next.js route example (Clerk and Supabase webhooks)

Minimal App Router routes that call Tenkyu when a user signs up. For a Vercel-ready direct signup flow (first-party device cookie, input validation, server-only client, honest limits) use [`examples/vercel-nextjs`](../vercel-nextjs). This folder holds the Clerk and Supabase webhook routes.

## 5-minute quickstart (Clerk)

You need a Next.js App Router project (Node 20.6 or newer: step 4 uses `node --env-file`), a Tenkyu **test key** (`tk_test_...`: once the hosted service is live, sign in with GitHub at the dashboard and press **Create test key** on the **Keys** page; before launch, keys come from Tenkyu directly) and a Clerk webhook endpoint (or none: step 4 fakes one).

1. **Install** (1 min). The client is not on npm yet, so `npm install tenkyu` does not work. Everything below starts from **a clone of github.com/tenkyuai/tenkyu** (`git clone https://github.com/tenkyuai/tenkyu`): build the client there once, then install the tarball into your own app (exact steps, tested: [`clients/js/README.md`](../../clients/js/README.md#install)). Then `npm install svix` (any 1.x or 2.x).
   ```bash
   cd /path/to/tenkyu/clients/js && npm install && npm pack          # writes /path/to/tenkyu/clients/js/tenkyu-0.1.0.tgz
   cd /your/app && npm install svix /path/to/tenkyu/clients/js/tenkyu-0.1.0.tgz
   ```
   This folder's own `package.json` says `"tenkyu": "file:../../clients/js"`: that path is right only while the folder stays inside the clone (`examples/nextjs-route`, two levels below `clients/js`). In your own app use the tarball path above, or `file:` plus the real relative path to the clone's `clients/js` (then run `npm install && npm run build` there first).
2. **Env** (1 min), in `.env.local` at your project root. Server only: never prefix these with `NEXT_PUBLIC_`.
   ```
   TENKYU_API_KEY=tk_test_...
   CLERK_WEBHOOK_SECRET=whsec_...        # Clerk dashboard, your endpoint, Signing Secret. For a local test: see the note below
   SIGNUP_CREDITS=100                    # your free credits per signup: your own number, in your own unit
   TENKYU_BASE_URL=http://127.0.0.1:8080 # optional: another Tenkyu host. Unset = https://api.tenkyu.dev
   ```
   **A local test secret must be `whsec_` followed by base64**, because Svix decodes everything after `whsec_` as base64. Make one:
   ```bash
   node -e "console.log('whsec_' + require('crypto').randomBytes(24).toString('base64'))"
   ```
   Put the same value in `.env.local` (the route and `test/simulate-clerk.mjs` both read it). In production use the one Clerk shows you.
3. **Copy two files** (1 min). Where they go matters, because the route imports the other file by a relative path:
   ```
   your-app/
     lib-tenkyu.ts                                  <- from this folder: in the folder that CONTAINS app/ (project root, or src/ if you use one)
     app/api/webhooks/clerk/route.ts                <- from this folder's app/api/webhooks/clerk/route.ts
   ```
   With those two locations the route's import, `from "../../../../lib-tenkyu"`, is already right: four levels up from `route.ts` is the folder that holds `app/`. Put them somewhere else (or use a `@/` alias) and change that one import line. Then put your database write in `saveCredits()` in `lib-tenkyu.ts`. In the Clerk dashboard subscribe the endpoint to `user.created`.
4. **First check, without Clerk** (2 min). `test/simulate-clerk.mjs` (copy it into your app as `test/simulate-clerk.mjs`) signs a `user.created` event the way Svix does (`new Webhook(secret).sign(msgId, new Date(), body)`) and POSTs it to your running route. `--env-file` needs Node 20.6+:
   ```bash
   npm run dev           # your app's own dev script: this example's package.json has one ("next dev")
   node --env-file=.env.local test/simulate-clerk.mjs http://localhost:3000/api/webhooks/clerk     # prints: 200 {"ok":true,"credits":100}
   node --env-file=.env.local test/simulate-clerk.mjs --direct                                     # no Next.js: the same verify + check, prints the decision
   ```
   `credits` is `Math.round(SIGNUP_CREDITS * credit_fraction)`; on a new customer's preset (`default`) an honest `allow` gives the full grant ([what each action gives](../../docs/api.md#what-allow-review-and-block-give)). The unit of `SIGNUP_CREDITS` is yours: Tenkyu only answers a fraction ([the credit unit](../../docs/api.md#what-allow-review-and-block-give)). The route sends `context: "server_webhook"` because a webhook has no visitor user agent or IP; without it every signup would get the weak reason `no user agent sent`. **That context is only for provider-to-server webhooks like this route: never send it on a route a visitor calls** (if you do, Tenkyu ignores it and answers `warnings: ["context_ignored_ip_or_ua_present"]`).
5. **Know when Tenkyu is not answering** (1 min). Signup keeps working when Tenkyu gives no real answer: `check()` returns `decision.degraded === true` with a reduced grant (default 25%), so the first symptom of a typo is a smaller grant, not an error. Three causes look alike in the credits and have different log lines, so read the line before you change anything:
   - `Tenkyu API key rejected: check TENKYU_API_KEY` (and the route's `tenkyu rejected the API key (401)`): Tenkyu answered 401. The key is wrong, revoked or has a stray quote or space. Fix `TENKYU_API_KEY`.
   - `TENKYU_API_KEY is empty or not set`: the variable is missing in the process that runs the route (`.env.local` is read at `next dev` start; restart it). No request is sent. The route does not crash: `lib-tenkyu.ts` builds the client on first use.
   - `Tenkyu unreachable or failing (...) at https://host` (and `tenkyu degraded decision: Tenkyu did not answer`): a wrong `TENKYU_BASE_URL`, a firewall or an outage. Fix `TENKYU_BASE_URL`.

   If your test prints a quarter of `SIGNUP_CREDITS`, find which of the three lines is in the log. `test/simulate-clerk.mjs --direct` prints the same distinction.

That is the integration. Everything below is detail.

## Files

- `app/api/webhooks/clerk/route.ts`: Clerk `user.created`, verified with Svix (works with svix 1.x and 2.x).
- `app/api/webhooks/supabase/route.ts`: Supabase database webhook, verified with a shared secret header.
- `lib-tenkyu.ts`: one server-side client, built on first use (`getTenkyu()`, `checkSignup()`; reads `TENKYU_API_KEY` and `TENKYU_BASE_URL`) and the `saveCredits()` stub for your database. Goes in the folder that holds `app/` (step 3).
- `test/simulate-clerk.mjs`: a signed fake Clerk event, to test the route locally.

Credits granted = `Math.round(GRANT * grantFraction(decision))`. If Tenkyu is unreachable the client fails open with a reduced grant (`failOpenCreditFraction`, default 0.25, `decision.degraded === true`), so signup never breaks and an outage is not a free-credit window. A 403, a 401 that is not Tenkyu's bad-key answer, or an HTML page (something in front of Tenkyu) makes `check()` throw `TenkyuError` with `code: "refused"`: both routes catch it, log it and grant 0, because failing open would turn a block into a free grant. Tenkyu's own bad-key 401 is logged by the client (`Tenkyu API key rejected: check TENKYU_API_KEY`) and gets the reduced grant: alert on that line. For a fuller recipe see `examples/vercel-nextjs/`.

## Environment variables (server only)

| Name | Purpose |
| --- | --- |
| `TENKYU_API_KEY` | `tk_live_...` or `tk_test_...` key |
| `SIGNUP_CREDITS` | Base grant, default 100 |
| `TENKYU_BASE_URL` | Optional: another Tenkyu host (https, or http for localhost). Unset = `https://api.tenkyu.dev` |
| `CLERK_WEBHOOK_SECRET` | Svix signing secret (`whsec_...`) from the Clerk dashboard |
| `CRON_SECRET` | Ginga drip only: the bearer secret your scheduler sends to the release route |
| `SUPABASE_WEBHOOK_SECRET` | Random string you also set as the `x-webhook-secret` header on the webhook |

No secrets go to the browser. Do not prefix any of these with `NEXT_PUBLIC_`, and never call Tenkyu from client components: the API key would ship in your bundle. Browsers only send the email and a device id to your own route.


## Ginga only: slow credit release (drip)

**Ginga plan only** (a running trial counts). Other plans get no `drip`, `/v1/activity` answers 403 `plan_required`, and nothing below changes your grant. On Ginga, `check()` answers `drip: {now, held}`: grant `GRANT * drip.now` now (`grantFraction(decision)` does that and falls back to `credit_fraction` in shadow mode, for a degraded decision and on other plans), keep `decision.id`, and release the held rest as the user really uses the product. Fractions are shares of your FULL grant. About 10 minutes, for the Clerk webhook and the direct signup route alike:

1. **Grant now.** Already in the Clerk route. Where the route calls `saveCredits(...)`, also save `decisionId` (null when `decision.degraded`), `dripNow` (`decision.drip.now` when `decision.drip` exists and neither `decision.shadow` nor `decision.degraded` is set, else null) and `earnBackRequires` (`decision.earn_back?.requires`). The webhook has no browser to hide anything from, but do not put the drip in Clerk's public metadata: keep it in your database.
2. **Record use.** Wherever your product spends credits, add to the user's running totals in your database (requests, distinct prompts, sessions, active minutes, credits spent). Hash prompts with your own secret if you send `prompt_fingerprints`; never send text.
3. **Release and earn back.** Copy `../vercel-nextjs/lib/drip.ts`, `lib/app-drip.ts` (implement the five `DripStore` functions on your database) and `app/api/cron/tenkyu-drip/route.ts`, fix the import paths, and call `runDrip` with the request id your webhook used:
   ```ts
   import { runDrip } from "./lib/drip";
   import { dripStore } from "./lib/app-drip";
   import { getTenkyu } from "./lib-tenkyu";                 // null (and a log line) when TENKYU_API_KEY is empty
   // Clerk: the check's request_id was `clerk_<user id>`. Direct signup: whatever you sent (the default is sha256 of the user id).
   const tenkyu = getTenkyu();
   if (tenkyu) await runDrip({ tenkyu, store: dripStore, requestIdFor: async (userId) => `clerk_${userId}` });
   ```
   Schedule it hourly (Vercel Cron with `CRON_SECRET`, or any cron). Each run sends running totals to `/v1/activity` (a user at most once a day), adds what Tenkyu releases (`released_total`, so a lost response is made up), and for a review whose `earnBackRequires` is `"email"` calls `/v1/earn-back` once the user's email is confirmed (Clerk: `email_addresses[].verification.status === "verified"`; check it from your own server-side Clerk lookup, never from a browser claim) and grants `extra_credit_fraction` once. A `"phone_or_card"` requirement needs a phone or card your own server verified (`tenkyu.earnBack(requestId, "phone_verified", { phone })`).

Release is slow on purpose and follows real use; do not promise users a date, and do not publish or guess limits. Untested against a real Clerk, Vercel Cron or a live Ginga account: the logic is tested with fakes in `../vercel-nextjs/test/drip_test.ts`, and these two routes are only type-checked. Try one sign-up and one report with a `tk_test_` key of a Ginga (or trial) account first.

`x-forwarded-for` is only trustworthy behind Vercel (or another proxy you control). Elsewhere a client can forge it.

This example is not installed or built in the Tenkyu repo; only the client is type-checked.
