import { Tenkyu, degradedDecision, type Decision, type SignupCheck } from "tenkyu";

// Server-only module. Never import this from a client component.
//
// The client is built on first use, not when this file is imported: an empty TENKYU_API_KEY must not crash the route module (a 500
// on every request before your code runs). Instead it logs one clear line per call and the signup gets the small fail-open share.
let client: Tenkyu | undefined;

export const KEY_MISSING_MESSAGE = "TENKYU_API_KEY is empty or not set: set it in .env.local (a tk_test_ key from the dashboard's Keys page); granting only the fail-open share until it is";

/** The client, or null (after logging why) when TENKYU_API_KEY is empty. Use `checkSignup` unless you need the client itself. */
export function getTenkyu(): Tenkyu | null {
  if (client) return client;
  const apiKey = (process.env.TENKYU_API_KEY ?? "").trim();
  if (apiKey === "") {
    console.error(KEY_MISSING_MESSAGE);
    return null;
  }
  client = new Tenkyu({
    apiKey,
    // Unset = https://api.tenkyu.dev. Set TENKYU_BASE_URL for a local or self-hosted service (the client reads the same
    // variable itself when baseUrl is absent; it is passed here so the setting is visible). https, or http for localhost only.
    baseUrl: process.env.TENKYU_BASE_URL || undefined,
  });
  return client;
}

/** `tenkyu.check()`, or the degraded fail-open decision (reduced grant) when there is no key. Throws what `check()` throws. */
export async function checkSignup(signup: SignupCheck): Promise<Decision> {
  const tenkyu = getTenkyu();
  return tenkyu ? tenkyu.check(signup) : degradedDecision(undefined, "tenkyu api key missing");
}

/**
 * Say why a decision is degraded, with the one setting to fix. A rejected key (Tenkyu answered 401) and an unreachable host look
 * the same in the credits, so the log must tell them apart: TENKYU_API_KEY for the first, TENKYU_BASE_URL for the second.
 */
export function logIfDegraded(decision: Decision): void {
  if (!decision.degraded) return;
  const reasons = decision.reasons ?? [];
  if (reasons.includes("tenkyu api key missing")) return; // getTenkyu() already said so
  if (reasons.includes("tenkyu api key rejected")) {
    console.error("tenkyu rejected the API key (401): reduced grant, check TENKYU_API_KEY (a current tk_test_ or tk_live_ key, no quotes or spaces)");
  } else {
    console.error("tenkyu degraded decision: Tenkyu did not answer, reduced grant, check TENKYU_BASE_URL and Tenkyu's status");
  }
}

export const GRANT = Number(process.env.SIGNUP_CREDITS ?? 100);

/**
 * Replace with your own write: save `credits` (and, on Ginga only, the decision id) for this Clerk user id in YOUR database,
 * for example `UPDATE users SET credits = credits + $1 WHERE clerk_id = $2`. Keep it safe to run twice: Clerk can deliver an
 * event more than once, and a retried delivery repeats the same `request_id`, so Tenkyu answers it the same way.
 */
export async function saveCredits(clerkUserId: string, credits: number, decisionId: string | null): Promise<void> {
  console.log("TODO save credits", { clerkUserId, credits, decisionId }); // ids and numbers only: never log the email
}
