"""Signup.context = "server_webhook": a provider's webhook (Clerk user.created, a Supabase auth webhook) has no visitor user agent
or IP by design, so their absence is not scored. Every other signal still applies."""
import pytest

from tenkyu import Guard, Signup
from tenkyu.guard import CONTEXT_IGNORED, SERVER_WEBHOOK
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


def test_an_ip_or_user_agent_with_the_context_means_it_is_not_a_webhook_so_the_context_is_ignored():
    # a visitor-facing route that sent the context by mistake must not switch the IP and user agent protection off
    g = Guard(clock=lambda: NOW)
    for i in range(8):
        last = g.check(Signup(email=f"user{i}x@gmail.com", ip="198.51.100.9", user_agent="python-requests/2.31", context=SERVER_WEBHOOK))
    assert last.action != "allow" and "ip_burst" in names(last)
    assert last.warnings == [CONTEXT_IGNORED] and last.to_dict()["warnings"] == [CONTEXT_IGNORED]
    # the same as the plain browser path, signal for signal
    plain = Guard(clock=lambda: NOW)
    for i in range(8):
        ref = plain.check(Signup(email=f"user{i}x@gmail.com", ip="198.51.100.9", user_agent="python-requests/2.31"))
    assert (last.action, last.score, sorted(names(last))) == (ref.action, ref.score, sorted(names(ref))) and ref.warnings == []
    assert "warnings" not in ref.to_dict()
    # either field is enough, and a missing user agent is scored again
    only_ip = Guard(clock=lambda: NOW).check(Signup(email="a@gmail.com", ip="198.51.100.20", context=SERVER_WEBHOOK))
    only_ua = Guard(clock=lambda: NOW).check(Signup(email="b@gmail.com", user_agent=BROWSER, context=SERVER_WEBHOOK))
    assert only_ip.warnings == only_ua.warnings == [CONTEXT_IGNORED] and "no_user_agent" in names(only_ip) and "no_user_agent" not in names(only_ua)
    # blank strings are "not sent": a real webhook route that passes empty fields along is still a webhook
    blank = Guard(clock=lambda: NOW).check(Signup(email="c@gmail.com", ip="  ", user_agent="", context=SERVER_WEBHOOK))
    assert blank.warnings == [] and names(blank) == set()


def test_a_misused_context_does_not_count_towards_webhook_burst():
    g = Guard(clock=lambda: NOW)
    for i in range(40):
        d = g.check(Signup(email=f"v{i}x@gmail.com", ip=f"203.0.{i}.1", user_agent=BROWSER, context=SERVER_WEBHOOK))
        assert "webhook_burst" not in names(d)
    assert g.store.count("webhook:all", 3600, NOW) == 0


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


def _hook(g, i, t, tag="u"):
    return g.check(Signup(email=f"{tag}{i}q{(i * 7919) % 10007}@gmail.com", context=SERVER_WEBHOOK, ts=t))


def test_webhook_burst_a_launch_spike_is_allowed_alone_a_review_with_one_more_signal_never_a_block():
    g = Guard(clock=lambda: NOW)
    for i in range(60):  # a customer's normal days: about 1 webhook signup every 25 minutes
        assert _hook(g, i, NOW - 3 * 86400 + i * 1500, "base").action == "allow"
    t0 = NOW - 7200
    out = [_hook(g, i, t0 + i * 3) for i in range(200)]  # 200 signups in 10 minutes
    assert all(d.action == "allow" and d.credit_fraction == 1.0 for d in out[:14])
    late = out[14:]
    # alone it is below review_at: an honest launch spike keeps its full credit and only carries the reason
    assert all(d.action == "allow" and d.credit_fraction == 1.0 and names(d) == {"webhook_burst"} for d in late)
    assert not any(d.action == "block" for d in out)
    # with one other weak signal it tips a review, with a way back that is not a verified email (a farm has inboxes)
    odd = g.check(Signup(email="qzxwvk9731@xkqjzpwv.io", context=SERVER_WEBHOOK, ts=t0 + 601))
    assert odd.action == "review" and set(names(odd)) == {"webhook_burst", "odd_domain"}
    assert odd.credit_fraction == 0.25 and odd.earn_back["requires"] == "phone_or_card"
    # and it is over when the spike is: a normal signup an hour later is a full allow again
    assert _hook(g, 999, t0 + 7000, "after").action == "allow"
    assert _hook(g, 1000, t0 + 7000, "after").credit_fraction == 1.0


def test_webhook_burst_is_relative_to_the_customers_usual_rate():
    # a busy customer: one webhook signup a minute for more than a day (10 per 10 minutes), so a usual 10 per window
    g = Guard(clock=lambda: NOW)
    t = NOW - 1.2 * 86400
    for i in range(1700):
        t += 60
        _hook(g, i, t, "busy")
    t += 60
    # 40 in ten minutes is 4 times the usual: past the floor of 15, below 8 times the usual: not a burst for this customer
    mid = [_hook(g, 3000 + j, t + j * 10, "mid") for j in range(40)]
    assert not any("webhook_burst" in names(d) for d in mid)
    # 8 times the usual or more is
    t += 600
    big = [_hook(g, 5000 + j, t + j * 5, "big") for j in range(100)]
    assert "webhook_burst" not in names(big[40]) and "webhook_burst" in names(big[99])
    # a customer whose usual day does not fit in the store (2000 events per key) has no baseline: the signal stays silent
    h = Guard(clock=lambda: NOW)
    t2 = NOW - 86400 * 1.1
    for i in range(1900):
        t2 += 40
        _hook(h, i, t2, "huge")
    for j in range(60):
        last = _hook(h, 7000 + j, t2 + 100 + j, "huge2")
    assert "webhook_burst" not in names(last)


def test_webhook_burst_floor_and_the_other_signals():
    g = Guard(clock=lambda: NOW)
    out = [_hook(g, i, NOW + i * 5) for i in range(14)]  # 14 in a minute: below the floor of 15
    assert all("webhook_burst" not in names(d) for d in out)
    assert "webhook_burst" in names(_hook(g, 14, NOW + 70))
    # it never turns another signal's review into a block, but a real block stays a block
    only = g.check(Signup(email="mix1@gmail.com", context=SERVER_WEBHOOK, ts=NOW + 71, links={"phone": "+15551239999"}))
    assert only.action == "allow" and only.credit_fraction == 1.0 and "webhook_burst" in names(only)  # alone: the reason, no review
    weak = g.check(Signup(email="qzxwvk9731@xkqjzpwv.io", context=SERVER_WEBHOOK, ts=NOW + 71))
    assert weak.action == "review" and "webhook_burst" in names(weak)  # one more weak signal tips it
    assert g.check(Signup(email="x@mailinator.com", context=SERVER_WEBHOOK, ts=NOW + 72)).action == "block"
    # shadow mode and dry runs
    g2 = Guard(clock=lambda: NOW)
    for i in range(14):
        _hook(g2, i, NOW + i)
    dry = g2.check(Signup(email="dry@gmail.com", context=SERVER_WEBHOOK, ts=NOW + 20), record=False)
    assert "webhook_burst" in names(dry) and g2.store.count("webhook:all", 600, NOW + 30) == 14  # not remembered


def test_webhook_burst_counts_every_signup_of_the_customer_not_per_network():
    # a farm that rotates everything still shares the one webhook route: the counter is customer-wide
    g = Guard(clock=lambda: NOW)
    last = None
    for i in range(20):
        last = g.check(Signup(email=f"f{i}z{i * 31}@gmail.com", device_id=f"dev{i}", links={"phone": f"+1555000{i:04d}"}, context=SERVER_WEBHOOK, ts=NOW + i))
    assert "webhook_burst" in names(last) and last.action == "allow" and last.credit_fraction == 1.0  # the counter is customer-wide; alone it is only a reason
