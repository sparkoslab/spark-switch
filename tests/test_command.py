"""The program as a person starts it."""
import os
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

from .helpers import ROOT, ctrl_c, wait, windowed

# writes down every program started, every address looked up or connected to, and every file opened for writing
WATCH = """import sys, runpy
def hook(name, a):
    bad = None
    if name in ("socket.getaddrinfo", "socket.connect") and ("127.0.0.1" in str(a[:2]) or "localhost" in str(a[:2])): return
    if name in ("subprocess.Popen", "os.system", "socket.getaddrinfo", "socket.sendto", "os.mkdir"): bad = name, str(a[0])
    if name == "socket.connect": bad = name, str(a[1])
    if name == "open" and isinstance(a[1], str) and set(a[1]) & set("wax+"): bad = name, str(a[0])
    if name == "open" and ".spark-os" in str(a[0]): bad = name, str(a[0])
    if bad: print("DID", *bad, flush=True)
sys.addaudithook(hook); sys.argv = ["spark_switch"] + sys.argv[1:]
runpy.run_module("spark_switch", run_name="__main__")"""


class Command(unittest.TestCase):
    def begin(self, *args, code=None, **env):
        p = subprocess.Popen([sys.executable, *(["-c", code] if code else ["-m", "spark_switch"]), *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **env}, **windowed())
        self.addCleanup(p.stdout.close)
        self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait()))
        return p

    def port(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def test_the_demo_touches_nothing(self):
        port = self.port()
        p = self.begin("--demo", "--port", str(port), code=WATCH)
        self.assertEqual(p.stdout.readline(), "Spark Switch is running. Open http://localhost:%d\n" % port)
        self.assertEqual(p.stdout.readline(), "Your apps use    http://localhost:%d/v1    with the model name  spark\n" % port)
        for path in ("/", "/api/state", "/app.js", "/v1/models"):
            wait(lambda: urllib.request.urlopen("http://localhost:%d%s" % (port, path), timeout=5).read())
        for path, body in (("api/switch", b'{"profile":"Small and quick"}'), ("api/find", b"{}"), ("v1/chat/completions", b'{"messages":[]}'), ("api/setup", b'{"machines":[],"profiles":[]}')):
            if path == "api/setup":
                wait(lambda: b'"job": null' in urllib.request.urlopen("http://localhost:%d/api/state" % port, timeout=5).read())
            urllib.request.urlopen(urllib.request.Request("http://localhost:%d/%s" % (port, path), body, {"X-Spark": "1"}), timeout=20).read()
        ctrl_c(p) if os.name == "nt" else p.terminate()
        self.assertEqual((p.wait(10), p.stdout.read()), (0, ""))

    def test_port_in_use(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            port = s.getsockname()[1]
            p = self.begin("--demo", "--port", str(port))
            out = p.communicate(timeout=20)[0]
        self.assertEqual(p.returncode, 1)
        self.assertRegex(out, r"^Port %d is already in use, maybe by another copy of Spark Switch\. Try: python3 -m spark_switch --demo --port \d+\n$" % port)

    def test_broken_settings_are_said_in_one_line(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "switch.yaml").write_text("machines:\n  - name: Desk\n")
            p = self.begin("--port", str(self.port()), SPARK_OS_FOLDER=t)
            out = p.communicate(timeout=20)[0]
        self.assertEqual((p.returncode, out.count("\n")), (1, 1), out)
        self.assertIn("machines, entry 1: has name, url", out)


if __name__ == "__main__":
    unittest.main()
