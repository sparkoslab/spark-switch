"""A running Spark Switch on a free port, with the demo's pretend machines behind it. No model runs, and nothing leaves this computer."""
import http.client
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from spark_switch import demo, web
from spark_switch.cluster import Cluster

ROOT = Path(__file__).resolve().parents[1]
GB = 10 ** 9


def windowed():
    """For Popen: a window of its own on Windows, where Ctrl-C goes to everybody in the same window. Elsewhere Ctrl-C switched on, which it isn't for tests run in the background."""
    return {"creationflags": subprocess.CREATE_NEW_CONSOLE} if os.name == "nt" else {"preexec_fn": lambda: signal.signal(signal.SIGINT, signal.SIG_DFL)}


def ctrl_c(p):
    """Press Ctrl-C in the window of a program started with windowed()."""
    if os.name == "nt":
        subprocess.run([sys.executable, "-c", "import ctypes, sys\nk = ctypes.windll.kernel32\nk.FreeConsole()\nk.AttachConsole(int(sys.argv[1]))\n"
                        "k.SetConsoleCtrlHandler(None, 1)\nk.GenerateConsoleCtrlEvent(0, 0)", str(p.pid)], check=True)
    else:
        p.send_signal(signal.SIGINT)


def wait(fn, what="", secs=15):
    end = time.time() + secs
    while True:
        got = fn()
        if got:
            return got
        if time.time() > end:
            raise AssertionError("waited too long: " + what)
        time.sleep(.02)


class Case(unittest.TestCase):
    def folder(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name).resolve() / "settings"

    def machine(self, name, models, loaded=(), says="one two three", speed=0):
        m = demo.Machine(name, {"gpu": "Test GPU", "vram": 48 * GB, "ram": 64 * GB, "models": models}, loaded, speed, says)
        self.addCleanup(m.srv.server_close)
        self.addCleanup(m.srv.shutdown)
        return m

    def cluster(self, settings, folder=None):
        """Without a folder it keeps nothing, like the demo."""
        self.c = Cluster(folder, None if folder else settings)
        self.addCleanup(self.c.close)
        return self.c

    def pair(self, speed=0):
        """Desk has a and b, Closet has t. a and t are loaded, a is active."""
        self.desk, self.closet = self.machine("Desk", {"a:1b": GB, "b:1b": 2 * GB}, ["a:1b"], speed=speed), self.machine("Closet", {"t:1b": GB}, ["t:1b"], speed=speed)
        c = self.cluster({"machines": [{"name": m.name, "url": m.url, "kind": "ollama", "stats": m.url} for m in (self.desk, self.closet)],
                          "profiles": [{"name": "A", "machine": "Desk", "model": "a:1b"}, {"name": "B", "machine": "Desk", "model": "b:1b"}, {"name": "T", "machine": "Closet", "model": "t:1b"}, {"name": "Both", "machine": "Desk", "also": ["Closet"], "model": "b:1b"}], "active": "A"})
        return c

    def settled(self):
        wait(lambda: self.c.job is None, "the switch to end")
        return self.c.active

    def seen(self):
        wait(lambda: all(m["look"] for m in self.c.state()["machines"]), "a look at every machine")

    def start(self, c, key=None, names=()):
        srv = web.start(web.reserve(0, False), web.Site(c), key, names)
        self.port = srv.server_address[1]
        c.watch()
        threading.Thread(target=srv.serve_forever, args=(.05,), daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            c.request(method, path, json.dumps(body) if isinstance(body, (dict, list)) else body, {k.replace("_", "-"): v for k, v in headers.items()})
            r = c.getresponse()
            self.heads = r.headers
            return r.status, r.read()
        finally:
            c.close()

    def do(self, path, body, code=200):
        got, out = self.ask("POST", "/api/" + path, body, X_Spark="1")
        self.assertEqual(got, code, out)
        return json.loads(out)

    def chat(self, model="spark", stream=False, **more):
        status, out = self.ask("POST", "/v1/chat/completions", {"model": model, "stream": stream, "messages": [{"role": "user", "content": "Hi"}], **more})
        return status, out if stream else json.loads(out)

    def question(self):
        """The last chat question Desk got. Its machine is also asked how it is, all the time."""
        return [a for a in self.desk.asked if a[1] == "/v1/chat/completions"][-1]
