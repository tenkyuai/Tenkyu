# Pricing

## The plans

| | Free | Kyu | Ginga | Enterprise |
|---|---|---|---|---|
| Price | $0 | $15/month or $144/year | $199/month or $1,990/year | Custom |
| Hosted checks | 1,000 a month | 25,000 a month | 250,000 a month | Your volume |
| What you get | The library, 1,000 hosted checks a month, and the free signup audit | Everything in Free, plus the shared farmer network, a daily disposable-domain list, and alerts | Everything in Kyu, plus drip credits that unlock as real users use them, usage signals after signup, a real-time network, plain reasons on every decision with a way back for honest users, a day-7 money-saved report, learning from your labels, 10 seats, custom rules and webhooks | Everything in Ginga, plus volume pricing, an uptime promise and a DPA |

- The library is MIT licensed, free forever, and is not a trial: `pip install tenkyu` (on PyPI, 0.3.0). It needs no key and makes no network calls.
- The free signup audit runs in your browser: your file is read there and is not uploaded.
- The hosted service is not generally available yet. It is in invite-only 7-day trials in shadow mode, where Tenkyu only watches and reports and nobody is refused. Prices above are what the plans are planned to cost, not a promise, and nobody has paid yet.
- The shared farmer network needs independent reports from two to three customers before it blocks someone, so one customer's mistake does not spread.
- [TODO(Or): write what happens when a plan's checks run out. The old text said the API keeps answering and never charges; confirm that still holds for the new plans before keeping it.]

The billing rules live with the hosted service, which is private.

The rest of this file is the market research behind the price. Prices there are other vendors' and may be out of date.

## What the market charges (entry paid plans, as reported)
| Tool | Free tier | Entry paid plan | Source |
|---|---|---|---|
| TrueGuard | 1k events/mo | $49.99/mo for 10k | https://shieldlabs.ai/blog/best-free-trial-abuse-prevention-tools (vendor-published; page says updated 2026-10-21; opened 2026-11-18) |
| check-mail.org (email only) | 1k/mo | $50/mo for 200k | https://check-mail.org/pricing |
| Fingerprint | 1k API calls/mo | $99/mo for 20k calls, then $4 per 1k | https://fingerprint.com/pricing/ (opened 2026-11-18) |
| Castle | 1k calls/mo | Pro $200/mo for 100k calls per the roundup; other sources have said about $99 (not re-checked, UNVERIFIED) | roundup above |
| IPQualityScore | 1k lookups/mo | from $99/mo (volume not stated) | roundup above |
| Verisoul | dashboard-only starter, no API | Professional from $249/mo | roundup above |
| Rupt | 500 tracked users/mo | Premium $299/mo | roundup above |
| SEON | none listed | $699/mo for 2,500 checks | roundup above |
| WorkOS Radar | first 1,000 checks free | $100/mo per 50k checks; includes device fingerprinting (20+ signals, per the page) | https://workos.com/radar (opened 2026-11-18) |
| Kaidn | 10,000 events/mo free, no card | paid plans above that; price not seen | https://pypi.org/project/kaidn/ (opened 2026-11-18; hosted API, needs a key; MIT client) |

Re-checked on 2026-11-18 (INTEL c24): rows with an "opened" date above were read that day; rows that say "roundup above" were read from the vendor-published roundup, not from each vendor. Not re-opened, so UNVERIFIED this run: check-mail.org ($50/mo for 200k) and the Fingerprint 14-day trial.

Reading: the cheapest paid plans cluster at $50 to $100 a month, and the roundup (published by one of the vendors in it) lists none of its eight tools as open source or self-hosted. Free tiers are not small: Kaidn gives 10,000 events a month, WorkOS 1,000 checks, Fingerprint 1,000 calls. A solo builder protecting a free tier is covered for free at low volume, which is why the hosted API has a free monthly allowance and no subscription (see stress-test.md).

## Why these prices
Kyu at $15 a month sits well under the $50 to $100 entry plans in the table. Ginga at $199 a month is for apps where farmers cost real money and the extra features (drip credits, labels, reports) pay for themselves. This is reasoning from list prices only. No one has been asked, and the numbers may change after the trials.

## What would change the numbers
- If friends say they would run the free library forever and never pay for hosting, the paid plan needs a different reason to exist (a shared store is the obvious one).
- If friends already pay a fingerprint vendor, Tenkyu's job is "the rules on top of the visitor id", and pricing should sit beside that bill, not replace it.
- If nobody has a farming problem yet, the product is early and pricing is premature.

## Friends-only feedback template
Send this yourself, to people you already know who run an app with free credits. Tenkyu's builder contacts nobody. Do not post it publicly or send it to strangers.

> I built a small open-source Python library that scores signups to catch people farming free credits. Could you spend 10 minutes trying it on your signup flow and answer three things?
> 1. Do you see fake or repeat signups on your free tier today? Roughly how many a week?
> 2. What did it flag that was right, and what did it flag that was a real user?
> 3. If a hosted version existed with a shared store and a review queue, what would you pay a month, if anything? (Be blunt. "Nothing" is a useful answer.)
> Quickstart is in the README: it takes about ten lines.

Record answers in a plain list with the person's first name and the date. Treat any figure as one data point, not a market.
