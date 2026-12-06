"""Signup.context = "server_webhook": a provider's webhook (Clerk user.created, a Supabase auth webhook) has no visitor user agent
or IP by design, so their absence is not scored. Every other signal still applies."""
import pytest

from tenkyu import Guard, Signup
from tenkyu.guard import SERVER_WEBHOOK
from tenkyu.webhooks import signup_from_clerk, signup_from_supabase

NOW = 1_700_000_000.0
BROWSER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"


def names(d):
    return {s.name for s in d.signals if s.score > 0}


def test_a_webhook_signup_is_not_scored_for_the_missing_user_agent():
    browser = Guard(clock=lambda: NOW).check(Signup(email="maya@gmail.com"))
    hook = Guard(clock=lambda: NOW).check(Signup(email="maya@gmail.com", context=SERVER_WEBHOOK))
    assert "no_user_agent" in names(browser) and browser.score == 0.25
    assert names(hook) == set() and hook.score == 0.0 and hook.reasons == []
    assert hook.action == "allow" and hook.credit_fraction == 1.0


def test_the_providers_ip_and_user_agent_are_ignored_not_scored():
    g = Guard(clock=lambda: NOW)
    # a webhook sender's own address would otherwise look like a burst of signups from one IP; its agent like a script
    for i in range(8):
        d = g.check(Signup(email=f"user{i}x@gmail.com", ip="198.51.100.9", user_agent="python-requests/2.31", context=SERVER_WEBHOOK))
        assert names(d) <= {"pattern_emails"} and d.action == "allow", (i, d.reasons)
    plain = Guard(clock=lambda: NOW)
    for i in range(8):
        last = plain.check(Signup(email=f"user{i}x@gmail.com", ip="198.51.100.9", user_agent="python-requests/2.31"))
    assert last.action != "allow"  # the same traffic as browser signups is flagged: the field changes the path, not the rules


def test_every_other_signal_still_applies_on_the_webhook_path():
    g = Guard(clock=lambda: NOW)
    assert g.check(Signup(email="someone@mailinator.com", context=SERVER_WEBHOOK)).action == "block"
    g.check(Signup(email="john@gmail.com", context=SERVER_WEBHOOK))
    d = g.check(Signup(email="j.o.h.n+free@gmail.com", context=SERVER_WEBHOOK))
    assert d.action == "block" and "alias_reuse" in names(d)
    assert g.check(Signup(email="x@", context=SERVER_WEBHOOK)).action == "block"  # invalid email
    # a verified phone (a link) still counts
    g.check(Signup(email="a1@gmail.com", links={"phone": "+15551230001"}, context=SERVER_WEBHOOK))
    assert "link_reuse" in names(g.check(Signup(email="b2@gmail.com", links={"phone": "+15551230001"}, context=SERVER_WEBHOOK)))


def test_browser_and_none_are_the_normal_path_and_other_values_are_refused():
    for ctx in (None, "browser"):
        assert "no_user_agent" in names(Guard(clock=lambda: NOW).check(Signup(email="maya@gmail.com", context=ctx)))
    for bad in ("webhook", "SERVER_WEBHOOK", "", 1, True):
        with pytest.raises(ValueError):
            Guard(clock=lambda: NOW).check(Signup(email="maya@gmail.com", context=bad))


def test_the_context_does_not_lift_a_starter_budget_or_change_anything_else():
    d = Guard.for_ai_apps(clock=lambda: NOW).check(Signup(email="maya@gmail.com", context=SERVER_WEBHOOK))
    assert d.action == "allow" and d.credit_fraction == 0.5 and d.limit == "starter budget until verified"
    v = Guard.for_ai_apps(clock=lambda: NOW).check(Signup(email="maya@gmail.com", links={"phone": "+15551230002"}, context=SERVER_WEBHOOK))
    assert v.credit_fraction == 1.0


def test_the_webhook_helpers_set_the_context():
    clerk = {"type": "user.created", "data": {"id": "u1", "primary_email_address_id": "e1",
                                             "email_addresses": [{"id": "e1", "email_address": "maya@gmail.com"}]}}
    assert signup_from_clerk(clerk).context == SERVER_WEBHOOK
    sb = {"type": "INSERT", "table": "users", "record": {"email": "ana@outlook.com", "created_at": "2023-11-14T22:13:20Z"}}
    assert signup_from_supabase(sb).context == SERVER_WEBHOOK
    d = Guard(clock=lambda: NOW).check(signup_from_clerk(clerk))
    assert d.action == "allow" and d.credit_fraction == 1.0 and d.reasons == []


def test_sign_webhook_makes_headers_that_verify_for_both_styles():
    import base64
    import json as _json
    from tenkyu.webhooks import WebhookError, sign_webhook, verify_webhook
    secret = "whsec_" + base64.b64encode(b"local-test-secret-0123456789abcd").decode()
    body = _json.dumps({"type": "user.created", "data": {"id": "user_1"}})
    for standard in (False, True):
        h = sign_webhook(secret, body, now=NOW, standard=standard)
        assert set(h) == ({"webhook-id", "webhook-timestamp", "webhook-signature"} if standard else {"svix-id", "svix-timestamp", "svix-signature"})
        verify_webhook(secret, h, body, now=NOW)
        verify_webhook(secret, h, body.encode(), now=NOW + 10)
        with pytest.raises(WebhookError):
            verify_webhook(secret, h, body + " ", now=NOW)  # the signature covers the exact bytes
        with pytest.raises(WebhookError):
            verify_webhook(secret, h, body, now=NOW + 3600)  # stale
    with pytest.raises(WebhookError):
        sign_webhook("whsec_not base64!!", body)
