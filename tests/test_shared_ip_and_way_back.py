"""Library behaviour added with the public-repo red-team fixes: crowd tiers, advisory signals, unmarked weak blocks.
Library only, no network, frozen clock."""
import random
import string

from tenkyu import BLOCK, REVIEW, Guard, Signal, Signup, guard as G

T0 = 1_700_000_000.0
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"


def _names(n, seed=3):
    r = random.Random(seed)
    return ["".join(r.choice(string.ascii_lowercase) for _ in range(r.randint(6, 10))) + str(i) for i in range(n)]


def _flood(n, step, ip="203.0.113.9"):
    g = Guard(clock=lambda: T0)
    r = random.Random(1)
    out = []
    for i, name in enumerate(_names(n)):
        out.append(g.check(Signup(email=f"{name}@gmail.com", ip=ip, device_id=f"v{r.getrandbits(64):x}", user_agent=UA, ts=T0 + i * step)))
    return out


def test_crowd_tiers_constants():
    assert G.CROWD_MAX_PER_HOUR == 60 and G.CROWD_MAX_PER_DAY == 200 and G.CROWD_REVIEW_FACTOR == 3


def test_tier1_one_ip_clean_identities_get_partial_credit_with_an_email_way_back():
    ds = _flood(40, 60)
    assert all(d.action != BLOCK for d in ds)
    assert ds[-1].action == REVIEW and ds[-1].credit_fraction > 0


def test_tier2_between_one_and_three_times_the_cap_is_a_review_with_no_credit_not_a_block():
    ds = _flood(150, 20)  # 150 in 50 minutes: over the first tier (60/h), under three times it
    late = ds[100:]
    assert all(d.action == REVIEW for d in late), {d.action for d in late}
    assert all(d.credit_fraction == 0.0 for d in late)
    assert all("verify a phone or card" in (d.limit or "") for d in late)


def test_far_above_three_times_the_cap_the_ip_rules_block_again():
    ds = _flood(260, 10)  # 260 in 43 minutes
    assert ds[-1].action == BLOCK


def test_tier2_credit_is_restored_by_a_verified_link():
    g = Guard(clock=lambda: T0, link_secret=b"k" * 16)
    r = random.Random(2)
    last = None
    for i, name in enumerate(_names(150)):
        last = g.check(Signup(email=f"{name}@gmail.com", ip="203.0.113.9", device_id=f"v{r.getrandbits(64):x}", user_agent=UA, ts=T0 + i * 20))
    assert last.credit_fraction == 0.0
    ok = g.check(Signup(email="real.person@gmail.com", ip="203.0.113.9", device_id="mine", user_agent=UA, ts=T0 + 3100,
                        links={"phone": "+14155550123"}))
    assert ok.action != BLOCK


def test_advisory_signal_alone_never_blocks_but_own_strong_signals_still_do():
    def ext(s, store, now):
        return Signal("ext_match", 0.95, "seen elsewhere")

    g = Guard(clock=lambda: T0, extra_signals=[ext], advisory_signals=["ext_match"])
    d = g.check(Signup(email="someone@acme.io", ip="198.51.100.1", device_id="d1", user_agent=UA, ts=T0))
    assert d.action == REVIEW
    plain = Guard(clock=lambda: T0, extra_signals=[ext])
    assert plain.check(Signup(email="someone@acme.io", ip="198.51.100.1", device_id="d1", user_agent=UA, ts=T0)).action == BLOCK
    # a disposable domain is blocked on its own score, advisory or not
    d2 = g.check(Signup(email="x@mailinator.com", ip="198.51.100.2", device_id="d2", user_agent=UA, ts=T0 + 1))
    assert d2.action == BLOCK


# --- blocks made by someone else's traffic (red team S10) and advisory evidence ---------------------------------------------
BOT_UA = "python-requests/2.31"


def _sg(email, ip, dev, ua=UA, ts=0.0):
    return Signup(email=email, ip=ip, device_id=dev, user_agent=ua, ts=T0 + ts)


def _owner_review(g):
    # eight honest signups on one shared address (a quiet network passes the first six unchecked); the last is a crowd review
    # with an email way back
    for i, n in enumerate(("a.one", "b.two", "c.three", "d.four", "e.five", "f.six", "g.seven", "owner.person")):
        d = g.check(_sg(f"{n}@gmail.com", "198.51.100.5", f"s{i}", ts=i * 30))
    assert d.action == "review"
    return d


def _foreign_burst(g, email, ip="203.0.113.9", dev="att"):
    for i in range(3):
        g.check(_sg(f"junk{i}.{dev}@gmail.com", ip, f"{dev}{i}", BOT_UA, ts=100 + i))
    b = g.check(_sg(email, ip, dev, BOT_UA, ts=110))
    assert b.action == BLOCK
    return b


def test_a_block_from_another_network_and_device_does_not_refuse_the_owners_earn_back():
    g = Guard(clock=lambda: T0 + 200)
    d = _owner_review(g)
    _foreign_burst(g, "owner.person@gmail.com")
    assert g.earn_back(d, "email_verified") > 0


def test_a_block_from_the_same_network_or_device_still_refuses_it():
    for ip, dev in (("198.51.100.99", "other"), ("203.0.113.9", "s7")):
        g = Guard(clock=lambda: T0 + 200)
        d = _owner_review(g)
        _foreign_burst(g, "owner.person@gmail.com", ip=ip, dev=dev)
        assert g.earn_back(d, "email_verified") == 0.0, (ip, dev)


def test_mark_blocked_has_no_origin_and_always_counts():
    g = Guard(clock=lambda: T0 + 200)
    d = _owner_review(g)
    g.mark_blocked(email="owner.person@gmail.com")
    assert g.earn_back(d, "email_verified") == 0.0


def test_a_signup_with_no_network_and_no_device_is_never_helped_by_origins():
    g = Guard(clock=lambda: T0 + 200)
    d = g.check(Signup(email="x.y@gmail.com", user_agent=BOT_UA, ts=T0))
    _foreign_burst(g, "x.y@gmail.com")
    tok = g._blocked_subject("xy@gmail.com", None)[0]
    assert g._blocked_count_tokens(tok, None, T0 + 200) >= 1  # nothing to compare: every block counts
    assert d is not None


def test_a_blocked_signup_from_elsewhere_is_not_a_repeat_for_the_owner():
    g = Guard(clock=lambda: T0 + 200)
    _foreign_burst(g, "real.owner@gmail.com")
    d = g.check(_sg("real.owner@gmail.com", "198.51.100.20", "owner-dev", ts=150))
    assert d.action == "allow" and "alias_reuse" not in {s.name for s in d.signals}
    again = g.check(_sg("real.owner+2@gmail.com", "203.0.113.9", "att", BOT_UA, ts=160))  # the same network coming back
    assert "alias_reuse" in {s.name for s in again.signals}


def test_advisory_evidence_does_not_make_a_weak_block_strong():
    net = lambda s, st, now: Signal("network_match", 0.5, "network_match: reported elsewhere")
    g = Guard(clock=lambda: T0 + 200, extra_signals=[net], advisory_signals={"network_match"}, unmarked_block_signals={"alias_reuse"})
    d = g.check(_sg("owner.person@gmail.com", "198.51.100.5", "d1"))
    b = g.check(_sg("owner.person+x@gmail.com", "198.51.100.5", "d1", ts=5))  # same actor, alias: weak block (plus advisory evidence)
    assert b.action == BLOCK and {s.name for s in b.signals if s.score > 0} == {"alias_reuse", "network_match"}
    assert g._blocked_count("ownerperson@gmail.com", None, T0 + 200) == 0  # the weak block left no mark
    assert d is not None
