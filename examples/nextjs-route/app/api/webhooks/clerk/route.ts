import { Webhook } from "svix";
import { grantFraction, TenkyuError } from "tenkyu";
import { tenkyu, GRANT } from "../../../../lib-tenkyu";

// Sketch: Clerk "user.created" webhook, verified with Svix before anything else.
export async function POST(req: Request) {
  const raw = await req.text(); // Svix signs the exact raw body
  let event: { type: string; data: { id: string; email_addresses?: { email_address: string }[] } };
  try {
    event = new Webhook(process.env.CLERK_WEBHOOK_SECRET!).verify(raw, {
      "svix-id": req.headers.get("svix-id") ?? "",
      "svix-timestamp": req.headers.get("svix-timestamp") ?? "",
      "svix-signature": req.headers.get("svix-signature") ?? "",
    }) as typeof event;
  } catch {
    return new Response("invalid signature", { status: 401 });
  }
  if (event.type !== "user.created") return new Response("ignored");

  let decision;
  try {
    decision = await tenkyu.check({
      email: event.data.email_addresses?.[0]?.email_address,
      request_id: `clerk_${event.data.id}`, // idempotent across webhook retries
    });
  } catch (err) {
    // Outages never get here: the client fails open (reduced grant). What does: a 403, a 401 that is not Tenkyu's own
    // bad-key answer, an HTML page (a WAF or gateway in front of Tenkyu: "refused") and a 400 or 404 (our request was
    // wrong). A retry would get the same answer, so do not make Clerk retry: grant nothing, log it, fix the cause.
    console.error("tenkyu check failed, no credits granted:", err instanceof TenkyuError ? `${err.code} (${err.status})` : "unexpected error");
    return Response.json({ ok: true, credits: 0 }); // store 0 credits for event.data.id and flag it for a look
  }
  // Ginga plan: grantFraction() is `drip.now` (the rest is held until the drip release below), else credit_fraction.
  const credits = Math.round(GRANT * grantFraction(decision));
  // ... store `credits` for event.data.id (e.g. in Clerk publicMetadata or your DB), and, to release held credit later (Ginga only):
  //     decisionId: decision.degraded ? null : decision.id, dripNow: decision.drip && !decision.shadow && !decision.degraded ? decision.drip.now : null,
  //     earnBackRequires: decision.earn_back?.requires ...
  return Response.json({ ok: true, credits });
}
