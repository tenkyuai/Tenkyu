// Make a signed Clerk `user.created` webhook locally, without Clerk. Svix signs "<id>.<timestamp>.<body>" with your whsec_ secret;
// `new Webhook(secret).sign(id, date, body)` makes that signature, and the headers below are what Clerk would send.
//
//   node --env-file=.env.local test/simulate-clerk.mjs http://localhost:3000/api/webhooks/clerk   # POST it to your running route
//   node --env-file=.env.local test/simulate-clerk.mjs --direct                                   # same steps, no Next.js needed
//
// Needs: npm install svix tenkyu (see clients/js/README.md for the tenkyu install) and, in .env.local:
//   TENKYU_API_KEY, CLERK_WEBHOOK_SECRET (any whsec_ value works locally: it only has to match between this script and the route),
//   SIGNUP_CREDITS (optional), TENKYU_BASE_URL (optional: a local service such as http://127.0.0.1:8080)
import { Webhook } from "svix";

const secret = process.env.CLERK_WEBHOOK_SECRET;
if (!secret) throw new Error("set CLERK_WEBHOOK_SECRET (any whsec_... value for a local test)");

// A fresh address every run: the same address twice is an alias signup, which Tenkyu blocks.
const event = {
  type: "user.created",
  data: {
    id: `user_test_${Date.now()}`,
    primary_email_address_id: "idn_1",
    email_addresses: [{ id: "idn_1", email_address: `tester${Math.random().toString(36).slice(2, 8)}@gmail.com` }],
  },
};
const body = JSON.stringify(event); // sign and send these exact bytes
const msgId = `msg_test_${Date.now()}`;
const when = new Date();
const headers = {
  "content-type": "application/json",
  "svix-id": msgId,
  "svix-timestamp": String(Math.floor(when.getTime() / 1000)),
  "svix-signature": new Webhook(secret).sign(msgId, when, body),
};

const target = process.argv[2];
if (target && target !== "--direct") {
  const res = await fetch(target, { method: "POST", headers, body });
  console.log(res.status, await res.text());
} else {
  // The route's own steps: verify the signature, then ask Tenkyu with context "server_webhook".
  const { Tenkyu, grantFraction } = await import("tenkyu");
  new Webhook(secret).verify(body, { "svix-id": headers["svix-id"], "svix-timestamp": headers["svix-timestamp"], "svix-signature": headers["svix-signature"] });
  const verified = JSON.parse(body); // svix 2.x verify() returns nothing; 1.x returns the event. Parse it yourself.
  const tenkyu = new Tenkyu({ apiKey: process.env.TENKYU_API_KEY, baseUrl: process.env.TENKYU_BASE_URL || undefined });
  const d = await tenkyu.check({
    email: verified.data.email_addresses[0].email_address,
    request_id: `clerk_${verified.data.id}`,
    context: "server_webhook",
  });
  const grant = Number(process.env.SIGNUP_CREDITS ?? 100);
  console.log({ action: d.action, credit_fraction: d.credit_fraction, reasons: d.reasons, degraded: d.degraded ?? false, credits: Math.round(grant * grantFraction(d)) });
}
