"""Writes src/tenkyu/data/sample_wave.csv, the made-up export behind `tenkyu audit --sample wave`. Same seed, same file.

1,000 ordinary signups over 14 days (most at mail providers, 40 colleagues of one company on one day, 30 people who sign up a second time) and one
farm: 700 accounts on one normal-looking domain in one day, 37 seconds apart, each with its own IP, device and browser. The farm writes
addresses that read like people's names, which is the harder case: the rule then waits for 200 signups, not 80.

    python benchmarks/wave_sample_gen.py
"""
import csv
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src" / "tenkyu" / "data" / "sample_wave.csv"
START = datetime(2026, 3, 2, tzinfo=timezone.utc)
FIRST = ("anna ben carla david emma finn grace hugo iris jack kira liam mona nils olga paul rosa sam tina uwe vera will xenia yann zoe "
         "adam bella chris dana erik fiona george hana ivan julia karl lena marco nina oscar petra quinn ralf sara tom ulla victor wendy").split()
LAST = ("smith lopez meyer chen wang zhang liu kim park novak rossi silva khan ivanov dubois jansen olsen berg costa moreau weber fischer "
        "sato tanaka nguyen tran patel singh garcia martin brown clark lewis young hall wright green baker adams nelson").split()
MAIL = ["gmail.com"] * 12 + ["outlook.com"] * 3 + ["yahoo.com"] * 2 + ["icloud.com"] * 2 + ["proton.me"]
AGENTS = [f"Mozilla/5.0 ({o}) AppleWebKit/537.36 Chrome/{v}.0 Safari/537.36"
          for o in ("Windows NT 10.0; Win64; x64", "Macintosh; Intel Mac OS X 10_15_7", "X11; Linux x86_64") for v in (142, 143, 144)]


def rows(seed: int = 7) -> list:
    r = random.Random(seed)
    out, used = [], set()

    def person(domain: str) -> str:
        while True:
            a, b = r.choice(FIRST), r.choice(LAST)
            name = r.choice((f"{a}.{b}", f"{a}{b}", f"{a[0]}.{b}", f"{b}.{a}"))
            if domain in MAIL:
                name += str(r.randrange(2, 99)) if r.random() < 0.6 else ""
            elif f"{name}@{domain}" in used:  # a catch-all inbox takes any name, so the farm adds a middle one
                name = f"{a}.{r.choice(FIRST)}.{b}"
            if f"{name}@{domain}" not in used:
                used.add(f"{name}@{domain}")
                return f"{name}@{domain}"

    def add(at: datetime, email: str, ip: str, label: str) -> None:
        out.append((at, email, ip, f"dev-{r.randrange(16 ** 10):010x}", r.choice(AGENTS), label))

    def ip() -> str:
        return f"{r.randrange(24, 200)}.{r.randrange(256)}.{r.randrange(256)}.{r.randrange(1, 255)}"

    for i in range(930):
        domain = r.choice(MAIL) if r.random() < 0.85 else f"{r.choice(LAST)}{r.choice(('studio', 'labs', 'design', 'works'))}.example"
        add(START + timedelta(seconds=r.randrange(14 * 86400)), person(domain), ip(), "real")
    for i in range(40):  # one company signs up on a Wednesday, from its office
        add(START + timedelta(days=2, hours=9, seconds=i * 300 + r.randrange(200)), person("brightoak.example"), "81.20.44.7", "real")
    for at, email, where, *_ in r.sample([x for x in out if x[1].endswith("@gmail.com") and x[0] < START + timedelta(days=9)], 30):
        name, domain = email.split("@")  # the same inbox once more, days later
        add(at + timedelta(days=r.randrange(1, 5)), f"{name}+{r.choice(('new', 'work', 'app'))}@{domain}", where, "real")
    for i in range(700):
        add(START + timedelta(days=10, hours=8, seconds=i * 37 + r.randrange(6)), person("maplehouse.example"), ip(), "farmer")
    return sorted(out)


if __name__ == "__main__":
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(("created_at", "email", "ip", "device_id", "user_agent", "label"))
        w.writerows((at.strftime("%Y-%m-%dT%H:%M:%SZ"), *rest) for at, *rest in rows())
    print(f"wrote {OUT}")
