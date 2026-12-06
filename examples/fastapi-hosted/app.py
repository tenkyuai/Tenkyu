"""Tenkyu hosted API from FastAPI: a sign-up route that asks Tenkyu and falls back to the local library if it cannot.

    pip install tenkyu fastapi uvicorn httpx
    export TENKYU_KEY=tk_test_...             # a test key shows real decisions; GRANT is your free credits per signup
    uvicorn app:app --port 8000

Settings (environment): TENKYU_KEY (required), TENKYU_BASE_URL (default https://api.tenkyu.dev; the old name TENKYU_URL is still read; use http://127.0.0.1:8080 for a local
service), GRANT (default 500), LOCAL_GUARD_DB (default tenkyu-local.db: the fallback's memory).

Rules this follows (the Tenkyu API docs, "Calling from Python, with fallback"): the account exists first, then ONE check with a
1.5 s deadline and a fresh request_id; any timeout, 5xx, 429 or degraded answer falls back to your own local Guard; a 401 or 403
is logged loudly every time, because it means a wrong key or a gateway in front of Tenkyu.
"""
import logging
import os
import uuid
from typing import Optional

import httpx
from fastapi import FastAPI, Request
from tenkyu import Guard, SQLiteStore, signup_from_request

log = logging.getLogger("signup")
GRANT = int(os.environ.get("GRANT", "500"))  # your free credits per signup
BASE_URL = os.environ.get("TENKYU_BASE_URL") or os.environ.get("TENKYU_URL") or "https://api.tenkyu.dev"  # TENKYU_URL: the old name, still read

app = FastAPI()
local = Guard(store=SQLiteStore(os.environ.get("LOCAL_GUARD_DB", "tenkyu-local.db")))  # your own rules, used only as the fallback
http = httpx.Client(base_url=BASE_URL, headers={"Authorization": "Bearer " + os.environ["TENKYU_KEY"]}, timeout=httpx.Timeout(1.5))


def hosted_check(body: dict, request_id: Optional[str] = None):
    """The hosted decision (a dict), or None when it cannot be used. Never raises. `request_id`: a fresh uuid4 per signup attempt,
    or a stable id of yours (a Clerk user id) when one check per user must survive a retried webhook."""
    try:
        r = http.post("/v1/check", json={**body, "request_id": request_id or str(uuid.uuid4())})
    except httpx.HTTPError as e:  # timeout, connection refused, DNS
        log.warning("hosted check failed (%r), using local rules", e)
        return None
    if r.status_code == 200:
        d = r.json()
        if not d.get("degraded"):
            return d
        log.warning("hosted check degraded, using local rules")
    elif r.status_code in (401, 403):  # a wrong key, or a WAF in front of Tenkyu: a mistake to fix, so be loud
        log.error("hosted check refused (%s): check TENKYU_KEY and any gateway rules", r.status_code)
    else:
        log.warning("hosted check unusable (%s), using local rules", r.status_code)
    return None


def decide(request: Request, email: str, device_id: Optional[str] = None):
    """(decision dict, source). Browser sign-up: send the visitor's IP and user agent."""
    s = signup_from_request(email, request.headers, request.client.host if request.client else None, device_id=device_id)
    d = hosted_check({"email": s.email, "ip": s.ip, "user_agent": s.user_agent, "device_id": s.device_id})
    if d is not None:
        return d, "hosted"
    local_d = local.check(s)
    return {"id": None, "action": local_d.action, "credit_fraction": local_d.credit_fraction}, "local"


@app.post("/signup")
async def signup(request: Request):
    body = await request.json()
    # 1. create the account in YOUR database first (omitted); Tenkyu never decides whether someone may sign up
    d, source = decide(request, body["email"], body.get("device_id"))
    # 2. grant credits by the verdict. allow = GRANT * credit_fraction, which is the whole grant unless your account uses
    #    the "ai" preset (see "What allow, review and block give" in the Tenkyu docs). Ginga only: grant drip["now"] instead.
    credits = int(GRANT * d["credit_fraction"])
    # 3. save `credits` (and d["id"], null on the fallback) for this user in your database (omitted)
    return {"ok": True, "credits": credits, "action": d["action"], "source": source}
