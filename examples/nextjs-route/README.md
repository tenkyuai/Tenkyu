# Next.js route example (Clerk and Supabase webhooks)

Minimal App Router routes that call Tenkyu when a user signs up. For a Vercel-ready direct signup flow (first-party device cookie, input validation, server-only client, honest limits) use [`examples/vercel-nextjs`](../vercel-nextjs). This folder holds the Clerk and Supabase webhook routes.

## 5-minute quickstart (Clerk)

You need a Next.js App Router project, a Tenkyu **test key** (`tk_test_...`: the dashboard's **Keys** page, or ask whoever runs your Tenkyu account) and a Clerk webhook endpoint (or none: step 4 fakes one).

1. **Install** (1 min). The client is not on npm yet: build it once, then install the tarball (exact steps, tested: [`clients/js/README.md`](../../clients/js/README.md#install)). Then `npm install svix` (any 1.x or 2.x).
   ```bash
   cd /path/to/tenkyu/clients/js && npm install && npm pack          # writes tenkyu-0.1.0.tgz
   cd /your/app && npm install svix /path/to/tenkyu/clients/js/tenkyu-0.1.0.tgz
   ```
2. **Env** (1 min), in `.env.local`. Server only: never prefix these with `NEXT_PUBLIC_`.
   ```
   TENKYU_API_KEY=tk_test_...
   CLERK_WEBHOOK_SECRET=whsec_...        # Clerk dashboard, your endpoint, Signing Secret (any whsec_ value for a local test)
   SIGNUP_CREDITS=100                    # your free credits per signup
   TENKYU_BASE_URL=http://127.0.0.1:8080 # optional: another Tenkyu host. Unset = https://api.tenkyu.dev
   ```
3. **Copy two files** (1 min): `lib-tenkyu.ts` next to your app code and `app/api/webhooks/clerk/route.ts` (fix the import path in the route), then put your database write in `saveCredits()` in `lib-tenkyu.ts`. In the Clerk dashboard subscribe the endpoint to `user.created`.
4. **First check, without Clerk** (2 min). `test/simulate-clerk.mjs` signs a `user.created` event the way Svix does (`new Webhook(secret).sign(msgId, new Date(), body)`) and POSTs it to your running route:
   ```bash
   npm run dev
   node --env-file=.env.local test/simulate-clerk.mjs http://localhost:3000/api/webhooks/clerk     # prints: 200 {"ok":true,"credits":100}
   node --env-file=.env.local test/simulate-clerk.mjs --direct                                     # no Next.js: the same verify + check, prints the decision
   ```
   `credits` is `Math.round(SIGNUP_CREDITS * credit_fraction)`. On a new customer's preset (`default`) an honest `allow` is the full 100; on the opt-in `ai` preset it is 50 ([what each action gives](../../docs/api.md#what-allow-review-and-block-give)). The route sends `context: "server_webhook"`: a webhook has no visitor user agent or IP, and without that field the missing user agent counts against every signup.

That is the integration. Everything below is detail; parts marked **Ginga only** are for the Ginga plan and Free and Kyu skip them.

## Files

- `app/api/webhooks/clerk/route.ts`: Clerk `user.created`, verified with Svix (works with svix 1.x and 2.x).
- `app/api/webhooks/supabase/route.ts`: Supabase database webhook, verified with a shared secret header.
- `lib-tenkyu.ts`: one server-side client instance (reads `TENKYU_BASE_URL`) and the `saveCredits()` stub for your database. Place it wherever fits your project and fix the import paths.
- `test/simulate-clerk.mjs`: a signed fake Clerk event, to test the route locally.

Credits granted = `Math.round(GRANT * grantFraction(decision))`, which is `credit_fraction` except on the Ginga plan (see "Ginga only: slow credit release (drip)"). If Tenkyu is unreachable the client fails open with a reduced grant (`failOpenCreditFraction`, default 0.25, `decision.degraded === true`), so signup never breaks and an outage is not a free-credit window. A 403, a 401 that is not Tenkyu's bad-key answer, or an HTML page (something in front of Tenkyu) makes `check()` throw `TenkyuError` with `code: "refused"`: both routes catch it, log it and grant 0, because failing open would turn a block into a free grant. Tenkyu's own bad-key 401 is logged by the client (`Tenkyu API key rejected: check TENKYU_API_KEY`) and gets the reduced grant: alert on that line. For a fuller recipe see `examples/vercel-nextjs/`.

## Ginga only: slow credit release (drip)

**Ginga plan only** (a running trial counts). Other plans get no `drip`, `/v1/activity` answers 403 `plan_required`, and nothing below changes your grant. On Ginga, `check()` answers `drip: {now, held}`: grant `GRANT * drip.now` now (`grantFraction(decision)` does that and falls back to `credit_fraction` in shadow mode, for a degraded decision and on other plans), keep `decision.id`, and release the held rest as the user really uses the product. Fractions are shares of your FULL grant. About 10 minutes, for the Clerk webhook and the direct signup route alike:

1. **Grant now.** Already in the Clerk route. Where the route calls `saveCredits(...)`, also save `decisionId` (null when `decision.degraded`), `dripNow` (`decision.drip.now` when `decision.drip` exists and neither `decision.shadow` nor `decision.degraded` is set, else null) and `earnBackRequires` (`decision.earn_back?.requires`). The webhook has no browser to hide anything from, but do not put the drip in Clerk's public metadata: keep it in your database.
2. **Record use.** Wherever your product spends credits, add to the user's running totals in your database (requests, distinct prompts, sessions, active minutes, credits spent). Hash prompts with your own secret if you send `prompt_fingerprints`; never send text.
3. **Release and earn back.** Copy `../vercel-nextjs/lib/drip.ts`, `lib/app-drip.ts` (implement the five `DripStore` functions on your database) and `app/api/cron/tenkyu-drip/route.ts`, fix the import paths, and call `runDrip` with the request id your webhook used:
   ```ts
   import { runDrip } from "./lib/drip";
   import { dripStore } from "./lib/app-drip";
   import { tenkyu } from "./lib-tenkyu";
   // Clerk: the check's request_id was `clerk_<user id>`. Direct signup: whatever you sent (the default is sha256 of the user id).
   await runDrip({ tenkyu, store: dripStore, requestIdFor: async (userId) => `clerk_${userId}` });
   ```
   Schedule it hourly (Vercel Cron with `CRON_SECRET`, or any cron). Each run sends running totals to `/v1/activity` (a user at most once a day), adds what Tenkyu releases (`released_total`, so a lost response is made up), and for a review whose `earnBackRequires` is `"email"` calls `/v1/earn-back` once the user's email is confirmed (Clerk: `email_addresses[].verification.status === "verified"`; check it from your own server-side Clerk lookup, never from a browser claim) and grants `extra_credit_fraction` once. A `"phone_or_card"` requirement needs a phone or card your own server verified (`tenkyu.earnBack(requestId, "phone_verified", { phone })`).

Release is slow on purpose and follows real use; do not promise users a date, and do not publish or guess limits. Untested against a real Clerk, Vercel Cron or a live Ginga account: the logic is tested with fakes in `../vercel-nextjs/test/drip_test.ts`, and these two routes are only type-checked. Try one sign-up and one report with a `tk_test_` key of a Ginga (or trial) account first.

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

`x-forwarded-for` is only trustworthy behind Vercel (or another proxy you control). Elsewhere a client can forge it.

This example is not installed or built in the Tenkyu repo; only the client is type-checked.
