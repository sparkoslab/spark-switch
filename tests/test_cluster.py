"""Changing models, against pretend machines and small programs that play an engine."""
import sys
import textwrap
import threading
import time
import unittest

from spark_switch import Problem, config
from spark_switch.cluster import Stopped

from .helpers import GB, Case, wait

ENGINE = textwrap.dedent('''
    import json, socket, sys
    from http.server import BaseHTTPRequestHandler, HTTPServer
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            b = json.dumps({"data": [{"id": "real-name"}]}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    socket.getfqdn = lambda name="": name    # the server asks the network for this computer's name first, 35 seconds on GitHub's Macs
    HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
''')


def port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Changing(Case):
    def test_one_machine_swaps(self):
        c = self.pair()
        c.switch("B")
        self.assertEqual(self.settled(), "B")
        self.assertEqual(list(self.desk.on), ["b:1b"])
        self.assertEqual([b for m, _, _, b in self.desk.asked if m == "POST"], [{"model": "a:1b", "keep_alive": 0}, {"model": "b:1b", "keep_alive": -1}])

    def test_two_machines_keep_both(self):
        c = self.pair()
        c.switch("T")
        self.assertEqual(self.settled(), "T")
        self.assertEqual((list(self.desk.on), list(self.closet.on), c.on), (["a:1b"], ["t:1b"], {"A", "T"}))
        c.switch("B")                                        # A is still on Desk, though it isn't the active one
        self.assertEqual((self.settled(), list(self.desk.on), c.on), ("B", ["b:1b"], {"B", "T"}))

    def test_a_model_over_two_machines_clears_both(self):
        c = self.pair()
        c.switch("T")
        self.settled()
        c.switch("Both")
        self.assertEqual((self.settled(), list(self.desk.on), list(self.closet.on), c.on), ("Both", ["b:1b"], [], {"Both"}))

    def test_a_model_nobody_asked_for_is_cleared_too(self):
        c = self.pair()                                      # t:1b sits on Closet, but no profile switched it on
        c.switch("Both")
        self.settled()
        self.assertEqual(list(self.closet.on), [])

    def test_the_old_one_finishes_first(self):
        c = self.pair()
        t = c.target("spark")
        c.switch("B")
        wait(lambda: c.job["step"] == "finishing")
        time.sleep(.2)
        self.assertEqual((c.job["step"], list(self.desk.on), c.state()["job"]["waiting"]), ("finishing", ["a:1b"], 1))
        got = []
        threading.Thread(target=lambda: got.append(c.target("whatever-an-app-calls-it"))).start()
        time.sleep(.1)
        self.assertEqual(got, [])                            # a new question waits for the new model
        c.done(t, True)
        self.assertEqual(self.settled(), "B")
        wait(lambda: got)
        self.assertEqual((got[0]["model"], c.answered), ("b:1b", 1))

    def test_dont_wait(self):
        c = self.pair()
        c.target("spark")
        c.switch("B")
        wait(lambda: c.job["step"] == "finishing")
        c.hurry()
        self.assertEqual(self.settled(), "B")

    def test_a_missing_model_brings_the_old_one_back(self):
        c = self.pair()
        c.c["profiles"][1]["model"] = "gone:1b"
        c.switch("B")
        self.assertEqual((self.settled(), list(self.desk.on)), ("A", ["a:1b"]))
        self.assertEqual(c.trouble, "B didn't start: Desk doesn't have a model called gone:1b. A is back")
        c.switch("T")
        self.settled()
        self.assertEqual(c.trouble, "")

    def test_a_machine_that_is_off(self):
        c = self.pair()
        self.closet.srv.shutdown()
        self.closet.srv.server_close()
        c.switch("T")
        self.assertEqual((self.settled(), list(self.desk.on)), ("A", ["a:1b"]))
        self.assertRegex(c.trouble, "^T didn't start: nothing answers at 127.0.0.1")

    def test_stop_while_loading(self):
        c = self.pair(speed=8)                               # b takes 2 s to load, a 1 s
        c.switch("B")
        wait(lambda: any(b and b.get("keep_alive") == -1 for *_, b in self.desk.asked))
        self.assertFalse(next(p for p in c.state()["profiles"] if p["name"] == "A")["active"])
        c.cancel()
        self.assertEqual((self.settled(), c.trouble), ("A", ""))

    def test_somebody_picks_another_one_meanwhile(self):
        c = self.pair(speed=4)
        c.switch("B")
        wait(lambda: c.job["step"] == "loading")
        c.switch("T")
        self.assertEqual((self.settled(), c.trouble), ("T", ""))

    def test_unknown_profile(self):
        with self.assertRaisesRegex(Problem, "no profile"):
            self.pair().switch("Z")

    def test_an_app_that_gives_up_waiting(self):
        c = self.pair()
        hold = c.target("spark")
        c.switch("B")
        wait(lambda: c.job["step"] == "finishing")
        with self.assertRaises(Stopped):
            c.target("spark", lambda: True)
        c.done(hold, False)
        self.settled()

    def test_who_answers(self):
        c = self.pair()
        c.watch()
        self.seen()
        for name, model, machine in (("spark", "a:1b", "Desk"), ("SPARK", "a:1b", "Desk"), (None, "a:1b", "Desk"), ("gpt-x", "a:1b", "Desk"), ("T", "t:1b", "Closet"), ("t:1b", "t:1b", "Closet"), ("b:1b", "b:1b", "Desk")):
            t = c.target(name)
            self.assertEqual((t["model"], t["machine"]), (model, machine), name)
        self.assertEqual(c.names(), ["spark", "A", "B", "T", "Both", "a:1b", "b:1b", "t:1b"])

    def test_an_engine_with_several_models_doesnt_say_what_is_loaded(self):
        m = self.machine("Desk", {"a": GB, "b": GB})
        c = self.cluster({})
        self.assertEqual(c.models(m.url, "openai"), {"models": ["a", "b"], "loaded": []})
        del m.spec["models"]["b"]
        self.assertEqual(c.models(m.url, "openai")["loaded"], [{"name": "a", "bytes": None}])

    def test_nothing_switched_on(self):
        m = self.machine("Desk", {"a": GB})
        c = self.cluster({"machines": [{"name": "Desk", "url": m.url, "kind": "ollama"}], "profiles": [{"name": "A", "machine": "Desk", "model": "a"}]})
        with self.assertRaisesRegex(Problem, "No model is switched on"):
            c.target("spark")


class Commands(Case):
    def saved(self, profiles, active=None):
        self.desk = self.machine("Desk", {"a": GB}, ["a"])
        folder = self.folder()
        config.save(folder / "switch.yaml", config.check({"machines": [{"name": "Desk", "url": self.desk.url, "kind": "ollama"}], "profiles": [{"name": "A", "machine": "Desk", "model": "a"}, *profiles], "active": active or "A"}))
        return self.cluster(None, folder)

    def test_starts_and_ends_an_engine(self):
        n = port()
        c = self.saved([{"name": "Big", "machine": "Desk", "url": "http://127.0.0.1:%d" % n, "kind": "openai", "start": [sys.executable, "-c", ENGINE, str(n)]}])
        c.switch("Big")
        self.assertEqual((self.settled(), c.trouble), ("Big", ""))
        child = c.children["Big"]
        self.addCleanup(lambda: child.poll() is None and child.kill())
        self.assertEqual((c.target("spark")["model"], list(self.desk.on)), ("real-name", []))          # the room Ollama used is free
        c.busy.clear()
        self.assertEqual(config.read(c.path)["active"], "Big")
        c.switch("A")
        self.assertEqual((self.settled(), list(self.desk.on)), ("A", ["a"]))
        self.assertIsNotNone(child.poll())

    def test_its_own_stop_command(self):
        n, note = port(), self.folder().parent / "stopped"
        c = self.saved([{"name": "Big", "machine": "Desk", "url": "http://127.0.0.1:%d" % n, "kind": "openai", "start": ["true"], "stop": [sys.executable, "-c", "import sys; open(sys.argv[1], 'w').close()", str(note)]}], "Big")
        c.switch("A")
        self.assertEqual((self.settled(), note.exists()), ("A", True))

    def test_a_command_that_fails(self):
        for start, says in (([sys.executable, "-c", "import sys; sys.exit('out of memory')"], "ended with error 1: out of memory"), (["/no/such/program"], "can't run /no/such/program")):
            c = self.saved([{"name": "Big", "machine": "Desk", "url": "http://127.0.0.1:%d" % port(), "kind": "openai", "start": start}])
            c.switch("Big")
            self.assertEqual((self.settled(), list(self.desk.on)), ("A", ["a"]))
            self.assertIn(says, c.trouble)

    def test_setup_keeps_commands_and_keys(self):
        c = self.saved([{"name": "Big", "machine": "Desk", "start": ["true"], "model": "x"}])
        c.c["machines"][0]["key"] = "secret"
        url = self.desk.url
        m = {"was": "Desk", "name": "Study", "url": url, "kind": "ollama"}
        c.setup({"machines": [m], "profiles": [{"was": "A", "name": "Daily", "machine": "Study", "model": "a"}]})
        self.assertEqual((c.active, c.on, c.c["machines"][0]["key"]), ("Daily", {"Daily"}, "secret"))
        self.assertEqual(config.read(c.path), c.c)
        c.setup({"machines": [{**m, "was": "Study", "url": "http://192.168.1.50:1"}], "profiles": []})
        self.assertEqual((c.active, c.c["machines"][0]["key"]), (None, ""))          # a key never goes to another address
        with self.assertRaisesRegex(Problem, "entry 1"):
            c.setup({"machines": [m], "profiles": [{"name": "X", "machine": "Study", "model": "a", "start": ["rm"]}]})

    def test_find(self):
        c = self.saved([])
        self.assertEqual(c.find(self.desk.url + "/v1"), [{"url": self.desk.url, "kind": "ollama", "models": ["a"]}])
        with self.assertRaisesRegex(Problem, "nothing answers"):
            c.find("http://127.0.0.1:%d" % port())


if __name__ == "__main__":
    unittest.main()
