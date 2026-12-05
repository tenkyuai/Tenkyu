"""Trusted shared networks (night shift 3, phase 4): honest classrooms, offices, campuses, carrier NATs and families get less friction,
and a farm imitating one is still caught.

The rules under test (src/tenkyu/guard.py):
  * a quiet network (no telltale in 24h) lets the first NET_TRUST_BASE human-looking signups an hour per IP through unchecked: each
    with its own device, a plain address, no script pace;
  * a network whose crowd earned its way back (a verified email at a crowd review, a phone or card) earns more: 2 + 8 per proof an
    hour, and the reputation lasts 30 days;
  * telltales on the network (alias or card reuse, patterns, blocks) withdraw it; device reuse, no device id, and a script pace never pass;
  * the shared-IP review tier (past 60 an hour), the per-/24 daily cap of 30 full grants and the "never a no-way-back block" rule stand;
  * a household of 2 may share a device (DEVICE_HOUSEHOLD_FREE); the third account on it is still reviewed.
"""
from tenkyu import ALLOW, BLOCK, REVIEW, Guard, Signup
from tenkyu import guard as G

T0 = 1_700_000_000.0
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
FIRST = ["ava", "ben", "chloe", "dan", "eva", "finn", "gal", "hana", "ido", "jade"]
LAST = ["cohen", "levi", "mizrahi", "katz", "baker", "stone", "rivera", "nguyen", "weber", "silva", "ortiz", "kim"]
IP = "203.0.113.40"


def person(i, tag="s"):
    return f"{FIRST[i % 10]}.{LAST[(i // 10) % len(LAST)]}.{tag}@gmail.com" if tag != "s" else f"{FIRST[i % 10]}.{LAST[(i // 10) % len(LAST)]}@gmail.com"


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


def make(**kw):
    clock = Clock()
    return Guard(clock=clock, link_secret=b"test-link-secret-0123456789", **kw), clock


def crowd(g, clock, n, start, gap=40.0, ip=IP, tag="s", offset=0, dev_prefix="d", links=None):
    """n people behind one IP, `gap` seconds apart, each with their own device. Returns the decisions."""
    out = []
    for i in range(n):
        clock.t = start + i * gap
        out.append(g.check(Signup(email=person(offset + i, tag), ip=ip, device_id=f"{dev_prefix}{tag}{offset + i}", user_agent=UA,
                                  ts=clock.t, links=links(i) if links else None)))
    return out


def allowed(ds):
    return sum(d.action == ALLOW for d in ds)


def test_a_quiet_office_or_carrier_network_is_not_asked_to_verify():
    g, clock = make()
    ds = crowd(g, clock, 6, T0, gap=300)
    assert [d.action for d in ds] == [ALLOW] * 6  # before: the third signup an hour from one IP was reviewed
    ds7 = crowd(g, clock, 3, T0 + 6 * 300, gap=300, offset=6)
    assert ds7[-1].action == REVIEW and ds7[-1].earn_back["requires"] == "email"  # past the base it is a crowd review again


def test_classroom_first_visit_earns_the_second_visit():
    g, clock = make()
    first = crowd(g, clock, 30, T0, gap=40)
    flagged = [d for d in first if d.action != ALLOW]
    assert allowed(first) >= G.NET_TRUST_BASE and flagged and all(d.action != BLOCK for d in first)
    clock.t = T0 + 30 * 40 + 600
    released = [g.earn_back(d, "email_verified") for d in flagged]  # the students verify their email: outcomes on this network
    assert all(x > 0 for x in released)
    second = crowd(g, clock, 30, T0 + 86400 + 3600, gap=40, offset=30)  # next lesson, other students, same school
    assert allowed(second) >= 28, [d.action for d in second]
    assert sum(d.action != ALLOW for d in second) < len(flagged) / 3


def test_same_visit_without_earned_way_backs_stays_a_review():
    g, clock = make()
    first = crowd(g, clock, 30, T0, gap=40)
    second = crowd(g, clock, 30, T0 + 86400 + 3600, gap=40, offset=30)  # nobody verified anything on this network
    assert allowed(second) == allowed(first)


def test_farm_imitating_a_classroom_with_no_earned_way_backs_is_capped():
    g, clock = make()
    ds = crowd(g, clock, 60, T0, gap=20)  # 60 distinct devices, plain addresses, human pace, one IP
    assert allowed(ds) <= G.NET_TRUST_BASE
    assert all(d.action != BLOCK for d in ds)  # never a no-way-back block from network volume alone
    assert all(d.earn_back is not None for d in ds if d.action == REVIEW)


def test_farm_with_inboxes_that_shows_telltales_cannot_keep_the_reputation():
    g, clock = make()
    first = crowd(g, clock, 24, T0, gap=40)
    clock.t = T0 + 24 * 40 + 60
    for d in first:
        if d.action == REVIEW:
            g.earn_back(d, "email_verified")  # a farm has real inboxes: it buys reputation with them
    # ...and then reuses one card across accounts: link_reuse is a telltale of the network
    card = lambda i: {"card": "fp_one_card"}
    crowd(g, clock, 10, T0 + 3600, gap=60, tag="x", offset=40, dev_prefix="x", links=card)  # 9 reuses against about 18 proofs
    after = crowd(g, clock, 12, T0 + 3600 + 700, gap=60, tag="y", offset=60, dev_prefix="y")
    assert allowed(after) <= 2  # the network is back to the old IP rules
    assert all(d.action != BLOCK for d in after)


def test_device_reuse_and_missing_device_ids_never_pass():
    g, clock = make()
    same = []
    for i in range(10):
        clock.t = T0 + i * 60
        same.append(g.check(Signup(email=person(i), ip=IP, device_id="one-device", user_agent=UA, ts=clock.t)))
    assert sum(d.action != ALLOW for d in same) >= 6  # the third account on a device and the volume rules
    g2, clock2 = make()
    none = []
    for i in range(10):
        clock2.t = T0 + i * 60
        none.append(g2.check(Signup(email=person(i), ip="203.0.113.41", user_agent=UA, ts=clock2.t)))
    assert allowed(none) <= 2  # no device id: nothing shows the crowd is made of different machines


def test_script_pace_never_passes():
    g, clock = make()
    ds = crowd(g, clock, 10, T0, gap=3)
    assert allowed(ds) <= 2


def test_shared_ip_review_tier_and_no_way_back_rule_stand_on_a_trusted_network():
    g, clock = make()
    net = g._net_token(IP)
    for i in range(12):  # an earned reputation: 12 crowd email way backs
        g.redeem_earn_back(f"k{i}", "email", 0.25, "email_verified", net=net)
    assert g._net_trust(net, T0) == G.CROWD_MAX_PER_HOUR
    ds = crowd(g, clock, 90, T0, gap=30, ip=IP)
    assert all(d.action != BLOCK for d in ds)
    tail = ds[G.CROWD_MAX_PER_HOUR + 5:]  # past 60 an hour from one address: the shared-IP review tier, a phone or card is the way back
    assert tail and all(d.action == REVIEW and d.credit_fraction == 0.0 and d.earn_back["requires"] == "phone_or_card" for d in tail)


def test_daily_cap_of_full_grants_still_binds_a_trusted_network():
    g, clock = make()
    net = g._net_token(IP)
    for i in range(12):
        g.redeem_earn_back(f"k{i}", "email", 0.25, "email_verified", net=net)
    ds = crowd(g, clock, 50, T0, gap=60)
    assert allowed(ds) == G.NETWORK_DAILY_CAP
    assert all(d.action == REVIEW for d in ds[G.NETWORK_DAILY_CAP:])


def test_only_crowd_releases_count_as_proof_and_each_signup_once():
    g, clock = make()
    net = g._net_token(IP)
    assert g.redeem_earn_back("a", "phone_or_card", 0.25, "phone_verified", links={"phone": "+15550001"}, net=net)[0] > 0
    assert g._net_trust(net, T0) == G.NET_TRUST_BASE  # an unusual signup's release says nothing about the crowd
    g.redeem_earn_back("b", "email", 0.25, "email_verified", net=net)
    g.redeem_earn_back("b", "email", 0.25, "email_verified", net=net)  # a second release for the same signup is refused
    assert g._net_trust(net, T0) == G.NET_TRUST_BASE  # one proof is not enough
    g.redeem_earn_back("c", "email", 0.25, "email_verified", net=net)
    assert g._net_trust(net, T0) == 2 + 2 * G.NET_TRUST_PER_PROOF
    g.redeem_earn_back("d", "email", 0.25, "phone_verified", links={"phone": "+15550002"}, net=net)  # a phone counts twice
    assert g._net_trust(net, T0) == 2 + 4 * G.NET_TRUST_PER_PROOF


def test_reputation_is_per_network_and_expires():
    g, clock = make()
    net = g._net_token(IP)
    for i in range(4):
        g.redeem_earn_back(f"k{i}", "email", 0.25, "email_verified", net=net)
    assert g._net_trust(net, T0 + 10) > G.NET_TRUST_BASE
    assert g._net_trust(g._net_token("198.51.100.7"), T0 + 10) == G.NET_TRUST_BASE  # another /24 starts from the base
    assert g._net_trust(net, T0 + G.NET_TRUST_WINDOW + 10) == G.NET_TRUST_BASE  # 30 days later the proofs are gone


def test_family_of_two_shares_a_device_and_the_third_account_is_reviewed():
    g, clock = make()
    out = []
    for i, gap in enumerate((0, 400, 4000)):
        clock.t = T0 + gap
        out.append(g.check(Signup(email=person(i + 50), ip="198.51.100.9", device_id="family-pc", user_agent=UA, ts=clock.t)))
    assert [d.action for d in out[:2]] == [ALLOW, ALLOW] and out[2].action == REVIEW
    assert {s.name for s in out[2].signals if s.score > 0} == {"device_reuse"}
    # seconds apart on one device is still a script, and a device that moved networks is not a household
    g2, clock2 = make()
    a = g2.check(Signup(email=person(1), ip="198.51.100.9", device_id="pc", user_agent=UA, ts=T0))
    b = g2.check(Signup(email=person(2), ip="198.51.100.9", device_id="pc", user_agent=UA, ts=T0 + 5))
    assert a.action == ALLOW and b.action == REVIEW
    c = g2.check(Signup(email=person(3), ip="203.0.113.77", device_id="pc2", user_agent=UA, ts=T0 + 600))
    d = g2.check(Signup(email=person(4), ip="192.0.2.77", device_id="pc2", user_agent=UA, ts=T0 + 900))
    assert d.action == REVIEW


def test_one_throwaway_does_not_cost_a_quiet_network_its_base():
    # red team n3p4: a single telltale (here a reused device by an outsider) used to zero the quiet base for 24 h
    g, clock = make()
    clock.t = T0
    g.check(Signup(email="throwaway1@gmail.com", ip=IP, device_id="shared-x", user_agent=UA, ts=T0))
    for k in range(2, 5):
        clock.t = T0 + k
        g.check(Signup(email=f"throwaway{k}@gmail.com", ip=IP, device_id="shared-x", user_agent=UA, ts=clock.t))
    ds = crowd(g, clock, 6, T0 + 4000, gap=300, offset=20)
    assert allowed(ds) >= 4
