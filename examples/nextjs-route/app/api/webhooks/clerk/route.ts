import { Webhook } from "svix";
import { grantFraction, TenkyuError } from "tenkyu";
import { checkSignup, logIfDegraded, GRANT, saveCredits } from "../../../../lib-tenkyu";

// Clerk "user.created" webhook, verified with Svix before anything else.
export async function POST(req: Request) {
  const raw = await req.text(); // Svix signs the exact raw body
  let event: {
    type: string;
    data: { id: string; primary_email_address_id?: string; email_addresses?: { id?: string; email_address: string }[] };
  };
  try {
    // verify() throws on a bad or stale signature. svix 1.x also returns the parsed event; svix 2.x returns nothing, so
    // parse the verified body yourself (this works with both).
    new Webhook(process.env.CLERK_WEBHOOK_SECRET!).verify(raw, {
      "svix-id": req.headers.get("svix-id") ?? "",
      "svix-timestamp": req.headers.get("svix-timestamp") ?? "",
      "svix-signature": req.headers.get("svix-signature") ?? "",
    });
    event = JSON.parse(raw);
  } catch {
    return new Response("invalid signature", { status: 401 });
  }
  if (event.type !== "user.created") return new Response("ignored");

  const emails = event.data.email_addresses ?? [];
  const email = (emails.find((e) => e.id === event.data.primary_email_address_id) ?? emails[0])?.email_address;

  let decision;
  try {
    decision = await checkSignup({
      email,
      request_id: `clerk_${event.data.id}`, // idempotent across webhook retries
      // A webhook has no visitor user agent or IP, by design: say so, or every signup gets the weak reason "no user agent sent".
      // ONLY for a provider-to-server webhook like this one. Never send it on a route a visitor calls.
      context: "server_webhook",
    });
  } catch (err) {
    // Outages never get here: the client fails open (reduced grant). What does: a 403, a 401 that is not Tenkyu's own
    // bad-key answer, an HTML page (a WAF or gateway in front of Tenkyu: "refused") and a 400 or 404 (our request was
    // wrong). A retry would get the same answer, so do not make Clerk retry: grant nothing, log it, fix the cause.
    console.error("tenkyu check failed, no credits granted:", err instanceof TenkyuError ? `${err.code} (${err.status})` : "unexpected error");
    return Response.json({ ok: true, credits: 0 }); // store 0 credits for event.data.id and flag it for a look
  }
  // decision.degraded: Tenkyu did not give a real answer, so `credits` below is the reduced fail-open grant and decision.id is not
  // usable. logIfDegraded says which setting to fix: TENKYU_API_KEY when the key was rejected (401) or is empty, TENKYU_BASE_URL
  // when Tenkyu was unreachable (a wrong URL looks exactly like an outage). Alert on that line.
  if (decision.degraded) logIfDegraded(decision);
  if (decision.warnings?.length) console.error("tenkyu warnings:", decision.warnings.join(",")); // e.g. context_ignored_ip_or_ua_present
  // Ginga plan: grantFraction() is `drip.now` (the rest is held until the drip release below), else credit_fraction.
  const credits = Math.round(GRANT * grantFraction(decision));
  // Store it in YOUR database (not in Clerk's public metadata). Ginga only, to release held credit later, also keep:
  //     dripNow: decision.drip && !decision.shadow && !decision.degraded ? decision.drip.now : null,
  //     earnBackRequires: decision.earn_back?.requires ...
  await saveCredits(event.data.id, credits, decision.degraded ? null : decision.id);
  return Response.json({ ok: true, credits });
}
