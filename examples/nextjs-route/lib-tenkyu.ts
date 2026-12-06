import { Tenkyu } from "tenkyu";

// Server-only module. Never import this from a client component.
export const tenkyu = new Tenkyu({
  apiKey: process.env.TENKYU_API_KEY!,
  // Unset = https://api.tenkyu.dev. Set TENKYU_BASE_URL for a local or self-hosted service (the client reads the same
  // variable itself when baseUrl is absent; it is passed here so the setting is visible). https, or http for localhost only.
  baseUrl: process.env.TENKYU_BASE_URL || undefined,
});
export const GRANT = Number(process.env.SIGNUP_CREDITS ?? 100);

/**
 * Replace with your own write: save `credits` (and, on Ginga only, the decision id) for this Clerk user id in YOUR database,
 * for example `UPDATE users SET credits = credits + $1 WHERE clerk_id = $2`. Keep it safe to run twice: Clerk can deliver an
 * event more than once, and a retried delivery repeats the same `request_id`, so Tenkyu answers it the same way.
 */
export async function saveCredits(clerkUserId: string, credits: number, decisionId: string | null): Promise<void> {
  console.log("TODO save credits", { clerkUserId, credits, decisionId }); // ids and numbers only: never log the email
}
