"""domain_wave: a farm that owns one normal-looking domain has as many inboxes as it likes, each with its own IP and device. Until
2026-12-26 every one of them got a full grant (0 of 300 and 1 of 1,000 noticed in a replay of a wave a company described in public).
The other half of this file is the price: people who share a domain honestly."""
import random
import string

import pytest

from tenkyu import ALLOW, BLOCK, REVIEW, Guard, Signup
from tenkyu import domains as D
from tenkyu.signals import normalize_email

T0, DAY = 1_800_000_000.0, 86400.0
FIRST = "anna ben carla david emma finn grace hugo iris jack kira liam mona nils olga paul rosa sam tina uwe".split()
LAST = "smith lopez meyer chen wang zhang liu kim park novak rossi silva khan ivanov dubois jansen".split()
AGENTS = [f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/{v}.0.0.0 Safari/537.36" for v in range(128, 147)]


def people(n):
    names = [f"{a}.{b}" for a in FIRST for b in LAST]
    random.Random(5).shuffle(names)
    return names[:n]


def random_names(n, seed=1):
    r = random.Random(seed)
    return ["".join(r.choice(string.ascii_lowercase + string.digits) for _ in range(6)) for _ in range(n)]


def sign_up(guard, addresses, start=T0, over=0.8 * DAY, networks=None, seed=2, **more):
    """One signup per address, evenly over `over` seconds; its own device, and its own network unless `networks` says how many."""
    r, out = random.Random(seed), []
    for i, email in enumerate(addresses):
        ip = f"{r.randrange(20, 200)}.{r.randrange(256)}.{r.randrange(256)}.{r.randrange(1, 255)}" if networks is None else f"91.20.{i % networks}.{i % 200 + 1}"
        who = dict(ip=ip, device_id=f"d{seed}-{start}-{i}", user_agent=r.choice(AGENTS), **more)
        out.append(guard.check(Signup(email=email, ts=start + over * i / len(addresses), **who)))
    return out


def fired(d):
    return {s.name for s in d.signals if s.score > 0}


@pytest.fixture
def guard():
    return Guard(clock=lambda: T0)


# --- the farm ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("address", ["{}@sunny.love", "{}@s{i}.sunnybrook.com"])
def test_a_wave_on_one_domain_gets_little(guard, address):
    out = sign_up(guard, [address.format(n, i=i) for i, n in enumerate(random_names(700))])
    assert sum(d.action == ALLOW for d in out) <= 120
    assert BLOCK not in {d.action for d in out}
    last = out[-1]
    assert last.action == REVIEW and "domain_wave" in fired(last)
    assert last.credit_fraction == 0.0 and last.earn_back["requires"] == "phone_or_card"  # its owner reads every inbox: an email proves nothing


def test_alias_services_count_together(guard):
    names = random_names(300)
    out = sign_up(guard, [f"{n}@{('duck.com', 'mozmail.com', 'passmail.net')[i % 3]}" for i, n in enumerate(names)])
    assert sum(d.action == ALLOW for d in out) == D.WAVE_ANYONE
    assert out[-1].credit_fraction == 0.25  # a random address is normal there: no reason to hold everything


def test_a_wave_written_with_real_names_is_capped_too(guard):
    out = sign_up(guard, [f"{n}@sunnybrook.com" for n in people(300)])
    assert sum(d.action == ALLOW for d in out) == D.WAVE_ANYONE
    assert out[-1].action == REVIEW and out[-1].credit_fraction == 0.25


def test_signups_without_an_ip_are_counted(guard):
    out = [guard.check(Signup(email=f"{n}@sunny.love", ts=T0 + i * 60)) for i, n in enumerate(random_names(200))]
    assert "domain_wave" in fired(out[-1])


def test_a_wave_of_twelve_days_is_not_its_own_excuse(guard):
    """Longer than that it is let through: by numbers it is the same as a partner or a mail provider we do not know (below)."""
    for day in range(12):
        out = sign_up(guard, [f"{n}@sunny.love" for n in random_names(300, seed=day)], start=T0 + day * DAY, seed=day)
    assert sum(d.action == ALLOW for d in out) <= 170


def test_one_yandex_inbox_is_one_person(guard):
    same = ["ivan.petrov@yandex.ru", "ivan-petrov@ya.ru", "ivan.petrov+x@yandex.com", "ivan.petrov@yandex.kz", "ivan-petrov@yandex.by"]
    assert {normalize_email(e) for e in same} == {"ivan.petrov@yandex.ru"}
    assert [d.action == ALLOW for d in sign_up(guard, same)] == [True, False, False, False, False]
    assert normalize_email("ivanpetrov@yandex.ru") != normalize_email("ivan.petrov@yandex.ru")


# --- honest people -----------------------------------------------------------------------------------------------------

def test_a_company_signs_up_its_staff_from_home_in_one_day(guard):
    assert {d.action for d in sign_up(guard, [f"{n}@nordlight.io" for n in people(200)])} == {ALLOW}


def test_an_office_behind_a_few_networks_is_left_to_the_ip_rules(guard):
    out = sign_up(guard, [f"s{100000 + i}@rivertonhigh.org" for i in range(180)], networks=3)
    assert not any("domain_wave" in fired(d) for d in out)


@pytest.mark.parametrize("domain", ["gmail.com", "hotmail.fr", "foxmail.com", "privaterelay.appleid.com", "stanford.edu"])
def test_people_at_a_mail_provider_or_university_are_strangers(guard, domain):
    assert not any("domain_wave" in fired(d) for d in sign_up(guard, [f"{n}@{domain}" for n in random_names(400)]))


def test_a_provider_we_do_not_know_is_recognised_by_its_past(guard):
    for day in range(14):
        out = sign_up(guard, [f"{n}@regiomail.lu" for n in random_names(110, seed=day)], start=T0 + day * DAY, seed=day)
    assert {d.action for d in out} == {ALLOW}


@pytest.mark.parametrize("domain", ["bigpartner.com", "duck.com"])
def test_people_who_come_every_day_are_reviewed_for_two_weeks_at_most(guard, domain):
    """Before: once more than 200 a day came, seven days a week, everybody past the first day was reviewed for ever."""
    names = [f"{a}.{b}{c}" for c in "abcdefghijklmnopqrstu" for a in FIRST for b in LAST]
    for day in range(18):
        out = sign_up(guard, [f"{n}@{domain}" for n in names[300 * day:300 * (day + 1)]], start=T0 + day * DAY, seed=day)
        if day >= 14:
            assert {d.action for d in out} == {ALLOW}, day


def test_short_staff_codes_every_day(guard):
    for day in range(5):
        out = sign_up(guard, [f"{'abcdefgh'[i % 8]}{'klmnop'[i % 6]}{1000 + i + 150 * day}@kestrel-group.com" for i in range(150)], start=T0 + day * DAY, seed=day)
        assert {d.action for d in out} == {ALLOW}


def test_a_few_people_with_hidden_addresses_are_allowed(guard):
    assert {d.action for d in sign_up(guard, [f"{n}@duck.com" for n in random_names(30)])} == {ALLOW}


def test_what_reads_like_a_person():
    assert not any(map(D.machine_local, "anna.berg aberg anna anna2 john.smith3 anna.smith795 xu ng.k bjorn mr.schmidt cwrd dvd j.o_hara sales s1234567 u204518 20391844 ab1234 1234567890 anna.berg1987".split()))
    assert all(map(D.machine_local, "x9k2p3 01mh07 anna48213 kqzvtr r7f2qa ab3cd".split()))


def test_a_broken_store_does_not_break_a_signup():
    class Broken:
        def values(self, *a):
            raise RuntimeError
    assert D.domain_wave(Broken(), T0, "x9k2p3@sunny.love") == D.domain_wave(Broken(), T0, None) == (None, False)


# --- found by the attack round of 2026-12-26 -----------------------------------------------------------------------------

def from_one_machine(guard, addresses, start, over=3600.0):
    return [guard.check(Signup(email=e, ts=start + over * i / len(addresses), ip="45.9.9.9", device_id=f"x{start}-{i}", user_agent=AGENTS[i % 19]))
            for i, e in enumerate(addresses)]


def test_a_domain_cannot_be_warmed_up_with_signups_that_get_nothing(guard):
    """330 blocked signups a day from one machine for three days, then a week of nothing: all of the next 630 got a full grant."""
    for day in range(3):
        from_one_machine(guard, [f"{n}@sunny.love" for n in random_names(330, seed=day)], T0 + day * DAY, over=0.8 * DAY)
    out = sign_up(guard, [f"{n}@sunny.love" for n in random_names(630, seed=50)], start=T0 + 11 * DAY)
    assert sum(d.action == ALLOW for d in out) <= 120


@pytest.mark.parametrize("bad,staff", [(200, [f"{n}@rival.io" for n in people(30)]), (80, [f"u{204500 + 37 * i}@rival.io" for i in range(30)])])
def test_made_up_addresses_at_a_rivals_domain_do_not_hurt_its_staff(guard, bad, staff):
    from_one_machine(guard, [f"{n}@rival.io" for n in random_names(bad)], T0)
    assert {d.action for d in sign_up(guard, staff, start=T0 + 7200, over=6 * 3600)} == {ALLOW}


def test_a_school_ending_that_anybody_can_buy_is_no_excuse(guard):
    assert sum(d.action == ALLOW for d in sign_up(guard, [f"{n}@sunny.edu.pl" for n in random_names(400)])) <= 120


@pytest.mark.parametrize("domain,n,networks,victims", [
    ("rival.io", 210, 7, [f"{n}@rival.io" for n in people(40)]),
    ("duck.com", 150, 7, [f"{n}@duck.com" for n in random_names(40, seed=8)])])
def test_a_few_machines_do_not_start_a_wave_for_others(guard, domain, n, networks, victims):
    """Before: 210 signups from 7 machines without a device id, or 84 from 3 for the alias services, and all 40 honest people were reviewed."""
    for i, name in enumerate(random_names(n, seed=9)):
        guard.check(Signup(email=f"{name}@{domain}", ts=T0 + i * 82800 / n, ip=f"45.{i % networks}.7.9", user_agent=AGENTS[i % 19]))
    assert {d.action for d in sign_up(guard, victims, start=T0 + 83000, over=3000)} == {ALLOW}


def test_an_odd_looking_domain_is_counted_as_well(guard):
    """Its signups are reviewed with an email way back, which the owner of the domain can always give: 700 of 700 full grants."""
    credit = 0.0
    for d in sign_up(guard, [f"{n}@kx7q9z.com" for n in random_names(700)]):
        credit += d.credit_fraction + (guard.earn_back(d, "email_verified") if d.earn_back else 0.0)
    assert credit <= 180


@pytest.mark.parametrize("networks", [1, 3])
def test_random_addresses_from_few_networks_are_counted_as_well(guard, networks):
    """At most 20 per network count for others, but a network's own signups all count for itself: 1,000 of 1,000 full grants after an email click."""
    full = 0
    for d in sign_up(guard, [f"{n}@sunny.love" for n in random_names(700)], networks=networks):
        full += d.credit_fraction + (guard.earn_back(d, "email_verified") if d.earn_back else 0.0) >= 1.0
    assert full <= 200 + 90 * networks  # one in seven of these names happens to read like a person's, and has the higher limit


def test_one_signup_with_an_ip_does_not_hide_the_others(guard):
    guard.check(Signup(email="zed41@sunny.love", ip="9.9.9.9", ts=T0))
    out = [guard.check(Signup(email=f"{n}@sunny.love", ts=T0 + 1 + i * 60)) for i, n in enumerate(random_names(300))]
    assert sum(d.action == ALLOW for d in out) <= 120


def test_two_bursts_around_midnight_are_not_four_busy_days(guard):
    midnight = T0 - T0 % DAY + DAY
    for k in (0, 2):
        sign_up(guard, [f"{n}@sunny.love" for n in random_names(79, seed=k)], start=midnight + k * DAY - 900, over=600, seed=k)
        sign_up(guard, [f"{n}{k}@sunny.love" for n in people(3)], start=midnight + k * DAY + 100, over=60, seed=k + 50)
    out = sign_up(guard, [f"{n}@sunny.love" for n in random_names(300, seed=7)], start=midnight + 13 * DAY)
    assert sum(d.action == ALLOW for d in out) <= 120


@pytest.mark.parametrize("address", ["s{}@uni-nordstadt.de", "u{}@kestrel-group.com", "{}@vip.qq.com", "13{}@vip.163.com"])
def test_student_and_staff_numbers_and_parts_of_a_provider(guard, address):
    assert {d.action for d in sign_up(guard, [address.format(1000000 + 7919 * i) for i in range(150)])} == {ALLOW}
