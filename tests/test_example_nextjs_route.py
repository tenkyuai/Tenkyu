"""examples/nextjs-route: the key problems a developer hits first (empty key, rejected key, unreachable host) are told apart, and an
empty key does not crash the route module. Runs the real lib-tenkyu.ts and test/simulate-clerk.mjs under Node against a local stand-in
for the hosted API (no network); svix is replaced by a stub. Skips when Node cannot run TypeScript or the JS client is not built."""
import json
import os
import pathlib
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "nextjs-route"
CLIENT = ROOT / "clients" / "js"
NODE = shutil.which("node")
BAD_KEY = b'{"error":{"code":"unauthorized","message":"missing or invalid API key"}}'
KEY = "tk_test_" + "x" * 43


def _node_ok():
    if not NODE or not (CLIENT / "dist" / "index.js").exists():
        return False
    out = subprocess.run([NODE, "-p", "process.versions.node"], capture_output=True, text=True).stdout.strip().split(".")
    return (int(out[0]), int(out[1])) >= (22, 18)  # type stripping on by default


pytestmark = pytest.mark.skipif(not _node_ok(), reason="needs Node 22.18+ and a built clients/js (npm run build there)")


class Stand:
    """A stand-in for the hosted API: records Authorization headers, answers 401 (bad key) or an allow."""

    def __init__(self, mode):
        self.mode, self.auth = mode, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                outer.auth.append(self.headers.get("Authorization"))
                if outer.mode == "401":
                    status, data = 401, BAD_KEY
                else:
                    status, data = 200, json.dumps({"id": "dec_1", "action": "allow", "score": 0, "credit_fraction": 1.0, "reasons": [], "signals": [],
                                                    "network_match": False, "credits_exhausted": False, "mode": "test"}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stand():
    made = []

    def make(mode="allow"):
        made.append(Stand(mode))
        return made[-1]
    yield make
    for s in made:
        s.close()


@pytest.fixture
def app(tmp_path):
    """A scratch app folder: node_modules/tenkyu -> the built client, node_modules/svix -> a stub, and the example's files copied in."""
    nm = tmp_path / "node_modules"
    (nm / "svix").mkdir(parents=True)
    (nm / "svix" / "package.json").write_text('{"name":"svix","type":"module","main":"index.js"}')
    (nm / "svix" / "index.js").write_text("export class Webhook { constructor(s) {} sign() { return 'v1,stub'; } verify() {} }\n")
    os.symlink(CLIENT, nm / "tenkyu")
    shutil.copy(EXAMPLE / "lib-tenkyu.ts", tmp_path / "lib-tenkyu.ts")
    (tmp_path / "test").mkdir()
    shutil.copy(EXAMPLE / "test" / "simulate-clerk.mjs", tmp_path / "test" / "simulate-clerk.mjs")
    (tmp_path / "package.json").write_text('{"type":"module"}')
    return tmp_path


def run(cwd, args, **env):
    base = {k: v for k, v in os.environ.items() if not k.startswith(("TENKYU", "CLERK", "SIGNUP"))}
    return subprocess.run([NODE, "--no-warnings", *args], cwd=cwd, env={**base, **env}, capture_output=True, text=True, timeout=60)


PROBE = """
import { getTenkyu, checkSignup, logIfDegraded } from "./lib-tenkyu.ts";   // importing must never throw
const lines = []; console.error = (m) => lines.push(String(m));
const d = await checkSignup({ email: "a@b.co", request_id: "r1" });
logIfDegraded(d);
console.log(JSON.stringify({ degraded: d.degraded ?? false, reasons: d.reasons, fraction: d.credit_fraction, client: getTenkyu() !== null, lines }));
"""


def probe(app, **env):
    (app / "probe.mjs").write_text(PROBE)
    r = run(app, ["probe.mjs"], **env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("value", ["", "   "])
def test_an_empty_key_does_not_crash_the_module_logs_the_variable_and_sends_nothing(app, stand, value):
    s = stand()
    out = probe(app, TENKYU_API_KEY=value, TENKYU_BASE_URL=s.url)
    assert out["client"] is False and out["degraded"] is True and out["fraction"] == 0.25
    assert any("TENKYU_API_KEY is empty or not set" in m for m in out["lines"]), out["lines"]
    assert not any("TENKYU_BASE_URL" in m for m in out["lines"])
    assert s.auth == []  # no request, so never an empty "Authorization: Bearer"


def test_a_missing_variable_is_the_same_as_an_empty_one(app):
    out = probe(app)
    assert out["client"] is False and any("TENKYU_API_KEY is empty or not set" in m for m in out["lines"])


def test_a_rejected_key_points_at_the_key_not_the_base_url(app, stand):
    s = stand("401")
    out = probe(app, TENKYU_API_KEY=KEY, TENKYU_BASE_URL=s.url)
    assert out["degraded"] is True and out["reasons"] == ["tenkyu api key rejected"]
    joined = "\n".join(out["lines"])
    assert "TENKYU_API_KEY" in joined and "TENKYU_BASE_URL" not in joined
    assert s.auth == ["Bearer " + KEY]


def test_an_unreachable_host_points_at_the_base_url_not_the_key(app):
    out = probe(app, TENKYU_API_KEY=KEY, TENKYU_BASE_URL="http://127.0.0.1:9")
    assert out["degraded"] is True and out["reasons"] == ["tenkyu unreachable"]
    joined = "\n".join(out["lines"])
    assert "TENKYU_BASE_URL" in joined and "TENKYU_API_KEY" not in joined


def test_a_good_key_gets_the_real_decision_and_no_log(app, stand):
    s = stand()
    out = probe(app, TENKYU_API_KEY=KEY + "\n", TENKYU_BASE_URL=s.url)
    assert out["degraded"] is False and out["fraction"] == 1.0 and out["lines"] == []
    assert s.auth == ["Bearer " + KEY]  # the trailing newline is not sent


SIM = ["test/simulate-clerk.mjs", "--direct"]
SECRET = "whsec_" + "dGVzdA=="


def test_the_simulator_names_an_empty_key_and_exits_before_calling_anything(app, stand):
    s = stand()
    r = run(app, SIM, CLERK_WEBHOOK_SECRET=SECRET, TENKYU_API_KEY="", TENKYU_BASE_URL=s.url)
    assert r.returncode == 1 and "TENKYU_API_KEY is empty or not set" in r.stderr
    assert s.auth == []


def test_the_simulator_says_key_rejected_after_a_401(app, stand):
    s = stand("401")
    r = run(app, SIM, CLERK_WEBHOOK_SECRET=SECRET, TENKYU_API_KEY=KEY, TENKYU_BASE_URL=s.url)
    assert r.returncode == 0, r.stderr
    assert "REJECTED the API key (401)" in r.stdout and "Check TENKYU_API_KEY" in r.stdout
    assert "TENKYU_BASE_URL" not in r.stdout and "did not answer" not in r.stdout


def test_the_simulator_says_check_the_base_url_when_nothing_answers(app):
    r = run(app, SIM, CLERK_WEBHOOK_SECRET=SECRET, TENKYU_API_KEY=KEY, TENKYU_BASE_URL="http://127.0.0.1:9")
    assert r.returncode == 0, r.stderr
    assert "Tenkyu did not answer" in r.stdout and "Check TENKYU_BASE_URL" in r.stdout
    assert "REJECTED" not in r.stdout


def test_the_simulator_prints_the_decision_on_a_good_key(app, stand):
    s = stand()
    r = run(app, SIM, CLERK_WEBHOOK_SECRET=SECRET, TENKYU_API_KEY=KEY, TENKYU_BASE_URL=s.url, SIGNUP_CREDITS="100")
    assert r.returncode == 0, r.stderr
    assert "credits: 100" in r.stdout and "degraded" in r.stdout and "REJECTED" not in r.stdout and "did not answer" not in r.stdout
