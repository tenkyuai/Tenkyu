import { timingSafeEqual } from "node:crypto";
import { tenkyu, GRANT } from "../../../../lib-tenkyu";

// Sketch: Supabase Database Webhook on INSERT into auth.users (or your profiles table).
// In the webhook config, add the HTTP header  x-webhook-secret: <SUPABASE_WEBHOOK_SECRET>.
function secretMatches(got: string | null): boolean {
  const a = Buffer.from(got ?? "");
  const b = Buffer.from(process.env.SUPABASE_WEBHOOK_SECRET!);
  return a.length === b.length && timingSafeEqual(a, b);
}

export async function POST(req: Request) {
  if (!secretMatches(req.headers.get("x-webhook-secret"))) {
    return new Response("unauthorized", { status: 401 });
  }
  const { type, record } = (await req.json()) as { type: string; record: { id: string; email?: string } };
  if (type !== "INSERT") return new Response("ignored");

  // context "server_webhook": a database webhook has no visitor user agent or IP, by design; without it every signup gets the weak
  // reason "no user agent sent". ONLY for a provider-to-server webhook like this one: never send it on a route a visitor calls.
  const decision = await tenkyu.check({ email: record.email, request_id: `supabase_${record.id}`, context: "server_webhook" });
  // degraded: Tenkyu was unreachable (a wrong TENKYU_BASE_URL looks the same), so this grant is the reduced fail-open share.
  // The client logs it once a minute; alert on it, or fix the URL.
  if (decision.degraded) console.error("tenkyu degraded decision: reduced grant, check TENKYU_BASE_URL and Tenkyu's status");
  if (decision.warnings?.length) console.error("tenkyu warnings:", decision.warnings.join(","));
  const credits = Math.round(GRANT * decision.credit_fraction);
  // ... update the row with `credits` and decision.id using the Supabase service-role client ...
  return Response.json({ ok: true, credits });
}
