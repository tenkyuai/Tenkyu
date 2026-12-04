import { dripStore } from "../../../../lib/app-drip";
import { runDrip } from "../../../../lib/drip";
import { getTenkyu } from "../../../../lib/tenkyu";

// Ginga plan only. Vercel Cron calls this (vercel.json: {"crons":[{"path":"/api/cron/tenkyu-drip","schedule":"7 * * * *"}]})
// and sends `Authorization: Bearer $CRON_SECRET`. Without CRON_SECRET the route refuses everything.
export async function GET(req: Request): Promise<Response> {
  const secret = process.env.CRON_SECRET ?? "";
  const given = req.headers.get("authorization") ?? "";
  const want = `Bearer ${secret}`;
  if (secret === "" || !sameText(given, want)) return Response.json({ error: "unauthorized" }, { status: 401 }); // the same answer with or without a secret set
  try {
    return Response.json(await runDrip({ tenkyu: getTenkyu(), store: dripStore }));
  } catch (err) {
    console.error("tenkyu drip run failed:", err instanceof Error ? err.name : "error"); // the next run starts again
    return Response.json({ error: "server_error" }, { status: 500 });
  }
}

/** Constant-time compare, so the secret cannot be guessed byte by byte. */
function sameText(a: string, b: string): boolean {
  const x = new TextEncoder().encode(a);
  const y = new TextEncoder().encode(b);
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}
