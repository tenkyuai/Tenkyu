import { grantFraction, TenkyuError } from "tenkyu";
import { checkSignup, logIfDegraded, GRANT } from "../../../lib-tenkyu";

export async function POST(req: Request) {
  const { email } = await req.json();
  let decision;
  try {
    decision = await checkSignup({
      email,
      // Behind Vercel the first hop is the real client IP; elsewhere it is spoofable.
      ip: req.headers.get("x-forwarded-for")?.split(",")[0]?.trim(),
      device_id: req.headers.get("x-device-id") ?? undefined, // set by your client-side fingerprint
      user_agent: req.headers.get("user-agent") ?? undefined,
    });
  } catch (err) {
    // Outages fail open inside the client (reduced grant). This is a refusal by something in front of Tenkyu (403, an HTML
    // page, a 401 that is not Tenkyu's bad-key answer) or a request error: grant nothing, and log it.
    console.error("tenkyu check failed, no credits granted:", err instanceof TenkyuError ? `${err.code} (${err.status})` : "unexpected error");
    return Response.json({ ok: true, credits: 0 });
  }
  if (decision.degraded) logIfDegraded(decision); // key rejected or empty: TENKYU_API_KEY; unreachable: TENKYU_BASE_URL
  if (decision.action === "block") return Response.json({ error: "signup_blocked" }, { status: 403 });
  const credits = Math.round(GRANT * grantFraction(decision)); // drip.now on Ginga, else credit_fraction
  // ... create the user and grant `credits` here ...
  return Response.json({ ok: true, credits, decision_id: decision.id });
}
