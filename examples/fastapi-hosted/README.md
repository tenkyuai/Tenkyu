# FastAPI + the Tenkyu hosted API

A sign-up route that asks Tenkyu, grants credits by the answer, and falls back to the local `tenkyu` library when the hosted API cannot answer. One file, about 60 lines: [`app.py`](app.py).

## 5-minute quickstart

You need Python 3.11 or newer and a Tenkyu **test key** (`tk_test_...`: once the hosted service is live, sign in with GitHub at the dashboard and press **Create test key** on the **Keys** page; before launch, keys come from Tenkyu directly). A test key shows the real decisions and is never charged.

```bash
pip install tenkyu fastapi uvicorn httpx
export TENKYU_API_KEY=tk_test_...
# export TENKYU_BASE_URL=http://127.0.0.1:8080 # only to use another Tenkyu host; the default is https://api.tenkyu.dev
uvicorn app:app --port 8000                     # run this in the folder that holds app.py

curl -s localhost:8000/signup -H 'content-type: application/json' \
  -H 'user-agent: Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36' \
  -d '{"email":"py.try@gmail.com","device_id":"3f2b8c1e-5a7d-4e90-b1c4-8d2a6f0e9b17"}'
# {"ok":true,"credits":500,"action":"allow","source":"hosted","decision_id":"dec_...","mode":"test"}
```

`credits` is `GRANT * credit_fraction`. `decision_id` is Tenkyu's id for the check (send it to `/v1/outcome` later) and `mode` is `test` for a `tk_test_` key; on the local fallback both are `null`. `GRANT` is your own number in your own unit (500 here, only a placeholder: `export GRANT=...`; [the credit unit](../../docs/api.md#what-allow-review-and-block-give)). `"source":"hosted"` means Tenkyu answered; stop the service or set `TENKYU_BASE_URL=http://127.0.0.1:9`, sign up again with a **new** email, and you get `"source":"local"`: your own library rules decided and the user still got credits. Use a fresh email on every try, and a different one from the other quickstarts if you follow two in a row (this one uses `py.try@`); the same address twice is an alias signup.

On a new customer's preset (`default`) an honest `allow` is the full grant. If you get half (`credit_fraction` 0.5), your account is on the opt-in `ai` preset, which holds half of every signup that did not verify a phone or card, and the held half is not given back: ask for the `default` preset, or send a verified phone or card as `links`. [What allow, review and block give](../../docs/api.md#what-allow-review-and-block-give).

## What it does

1. Build the signup from the request (`signup_from_request`: client IP from your trusted proxy hops, the User-Agent header, your device id).
2. `POST /v1/check` once, with a fresh `request_id`, a 1.5 s deadline and no retry.
3. Any timeout, connection error, 5xx, 429 or `degraded: true` answer: decide with the local `Guard` instead (its history is kept in `tenkyu-local.db`).
4. A 401 or 403 is logged at error level every time (`check TENKYU_API_KEY and any gateway rules`): a wrong key, or a gateway in front of Tenkyu. An empty or malformed `TENKYU_API_KEY` is logged as `TENKYU_API_KEY is empty or invalid`, nothing is sent (never an empty `Authorization: Bearer`), and your local rules decide.
5. Grant `int(GRANT * credit_fraction)`. Store `d["id"]` (null on the fallback: do not send it to `/v1/outcome`).

Timeouts, the fallback rule and every field: [the API reference](../../docs/api.md). Behind a proxy, pass `trusted_proxies=N` to `signup_from_request` (it trusts only the last N hops of `X-Forwarded-For`); without a proxy the connection's own address is used.

## Clerk or another webhook

A webhook has no visitor IP or user agent. Verify the signature with the library, then send the email with `"context": "server_webhook"`, because a webhook has no visitor user agent or IP. **That context is only for provider-to-server webhooks; never send it on a route a visitor calls** (with an `ip` or `user_agent` in the same request, Tenkyu ignores it and the answer has `warnings: ["context_ignored_ip_or_ua_present"]`):

```python
from tenkyu.webhooks import verify_webhook, signup_from_clerk   # stdlib only; verify_webhook raises WebhookError on a bad signature

verify_webhook(os.environ["CLERK_WEBHOOK_SECRET"], request.headers, raw_body)
event = json.loads(raw_body)
signup = signup_from_clerk(event)                               # None unless it is a user.created event
d = hosted_check({"email": signup.email, "context": "server_webhook", "links": signup.links}, request_id="clerk_" + event["data"]["id"])  # from app.py
```

The Clerk user id as `request_id` makes a retried webhook one check (same answer, charged once). To test the route without Clerk: `from tenkyu.webhooks import sign_webhook; sign_webhook(secret, raw_body)` returns the `svix-id`, `svix-timestamp` and `svix-signature` headers (`standard=True` for the Standard Webhooks names Supabase Auth hooks use).

## Ginga only

The slow credit release (drip) is for the Ginga plan; Free and Kyu skip it. `/v1/activity` answers 403 `plan_required` on other plans, and the answer carries no `drip`. The logic, with pseudocode, is in the API docs ("Getting Ginga, and the drip logic"), which Ginga customers get.

## Test

`python -m pytest tests/test_example_fastapi_hosted.py` in the repository: the app against a stand-in for the hosted API, no network.
