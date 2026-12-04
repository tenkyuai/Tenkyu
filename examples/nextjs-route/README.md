# Next.js route example

Minimal App Router routes that call Tenkyu when a user signs up.

For a Vercel-ready direct signup flow (first-party device cookie, input validation, server-only client, honest limits) use [`examples/vercel-nextjs`](../vercel-nextjs). This folder keeps the Clerk and Supabase webhook sketches.

- `app/api/signup/route.ts`: direct signup check (email from body, IP from `x-forwarded-for`, device id from an `x-device-id` header your client sets).
- `app/api/webhooks/clerk/route.ts`: Clerk `user.created`, verified with Svix.
- `app/api/webhooks/supabase/route.ts`: Supabase database webhook, verified with a shared secret header.
- `lib-tenkyu.ts`: one server-side client instance. Place it wherever fits your project and fix the import paths.

Credits granted = `Math.round(GRANT * grantFraction(decision))`, which is `credit_fraction` except on the Ginga plan (see "Ginga: slow credit release (drip)"). If Tenkyu is unreachable the client fails open with a reduced grant (`failOpenCreditFraction`, default 0.25, `decision.degraded === true`), so signup never breaks and an outage is not a free-credit window. A 403, a 401 that is not Tenkyu's bad-key answer, or an HTML page (something in front of Tenkyu) makes `check()` throw `TenkyuError` with `code: "refused"`: both routes catch it, log it and grant 0, because failing open would turn a block into a free grant. Tenkyu's own bad-key 401 is logged by the client (`Tenkyu API key rejected: check TENKYU_API_KEY`) and gets the reduced grant: alert on that line. For a fuller recipe see `examples/vercel-nextjs/`.

## Ginga: slow credit release (drip)

**Ginga plan only** (a running trial counts). Other plans get no `drip`, `/v1/activity` answers 403 `plan_required`, and nothing below changes your grant. On Ginga, `check()` answers `drip: {now, held}`: grant `GRANT * drip.now` now (`grantFraction(decision)` does that and falls back to `credit_fraction` in shadow mode, for a degraded decision and on other plans), keep `decision.id`, and release the held rest as the user really uses the product. Fractions are shares of your FULL grant. About 10 minutes, for the Clerk webhook and the direct signup route alike:

1. **Grant now.** Already in both routes. Where the `// ...store` comment is, also save `decisionId` (null when `decision.degraded`), `dripNow` (`decision.drip.now` when `decision.drip` exists and neither `decision.shadow` nor `decision.degraded` is set, else null) and `earnBackRequires` (`decision.earn_back?.requires`). The webhook has no browser to hide anything from, but do not put the drip in Clerk's public metadata: keep it in your database.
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
| `CLERK_WEBHOOK_SECRET` | Svix signing secret (`whsec_...`) from the Clerk dashboard |
| `CRON_SECRET` | Ginga drip only: the bearer secret your scheduler sends to the release route |
| `SUPABASE_WEBHOOK_SECRET` | Random string you also set as the `x-webhook-secret` header on the webhook |

No secrets go to the browser. Do not prefix any of these with `NEXT_PUBLIC_`, and never call Tenkyu from client components: the API key would ship in your bundle. Browsers only send the email and a device id to your own route.

`x-forwarded-for` is only trustworthy behind Vercel (or another proxy you control). Elsewhere a client can forge it.

This example is not installed or built in the Tenkyu repo; only the client is type-checked.
