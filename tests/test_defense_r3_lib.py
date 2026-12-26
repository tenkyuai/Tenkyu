"""Defense round 3 (library): an NFKC bomb must cost about as much as a normal address."""
import sys
import time
import unicodedata

from tenkyu import Guard, Signup, lookalike, signals

BOMB = "\ufdfa" * 4000 + "@gmail.com"  # 4,010 chars raw, ~73,000 after NFKC


def _best(fn, n=5):
    best = 1e9
    for _ in range(n):
        t = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t)
    return best


def test_nfkc_expansion_over_cap_is_invalid_everywhere():
    assert len(BOMB) <= signals._MAX_RAW_EMAIL
    assert len(unicodedata.normalize("NFKC", BOMB)) > 70000
    assert signals.normalize_email(BOMB) is None
    assert signals.is_plain(BOMB, "a@b.com") is False
    assert lookalike._raw_parts(BOMB) is None
    assert lookalike.lookalike_signal(None, BOMB) is None
    assert lookalike.lookalike_target("\ufdfa" * 100 + ".com") is None  # domain path: over 1,024 after NFKC


def test_nfkc_bomb_check_costs_about_one_normal_check():
    def run(email):
        g = Guard()
        i = [0]

        def one():
            i[0] += 1
            g.check(Signup(email=email, ip=f"198.51.100.{i[0] % 250 + 1}", user_agent="Mozilla/5.0"))
        return _best(one)

    normal = run("maya.cohen@gmail.com")
    bomb = run(BOMB)
    assert bomb < max(normal * 3, 0.004), (bomb, normal)


def test_bomb_cleaning_is_fast_and_cached():
    signals.normalize_email(BOMB)
    t = time.perf_counter()
    for _ in range(50):
        signals.normalize_email(BOMB)
        lookalike._raw_parts(BOMB)
    assert (time.perf_counter() - t) / 50 < 0.002


def test_normal_emails_clean_exactly_as_before():
    cases = {
        "Maya.Cohen+x@GoogleMail.com": "mayacohen@gmail.com",
        "ａｌｉｃｅ＠ｇｍａｉｌ．ｃｏｍ": "alice@gmail.com",
        "al\u200bice@gm\u00adail.com": "alice@gmail.com",
        "user@exa\ufe0fmple.com": "user@example.com",
        "x" * 200 + "@example.com": "x" * 200 + "@example.com",
    }
    for raw, want in cases.items():
        assert signals.normalize_email(raw) == want, raw


def test_invisible_regex_matches_the_reference_function_for_every_code_point():
    for cp in range(sys.maxunicode + 1):
        ch = chr(cp)
        assert bool(signals._INVISIBLE_RE.match(ch)) == signals._invisible(ch), hex(cp)


def test_clean_text_matches_reference_loop_on_samples():
    def ref(v):
        return "".join(c for c in unicodedata.normalize("NFKC", v) if not signals._invisible(c))
    for v in ("plain", "ｆｕｌｌ\u200bwidth", "a\u00adb\u034fc\ufe0f", "\U000e0100x\u2060y", "שלום\u200f", "ﷺ", ""):
        assert signals._clean_text(v) == ref(v)
