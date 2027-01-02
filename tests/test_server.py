"""What apps and the page get, over real HTTP."""
import http.client
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from spark_switch import web

from .helpers import GB, Case, wait


class Apps(Case):
    def test_models(self):
        self.start(self.pair())
        self.seen()
        out = json.loads(self.ask("GET", "/v1/models")[1])
        self.assertEqual((out["object"], out["data"][0]["id"], len(out["data"])), ("list", "spark", 8))

    def test_an_answer_in_one_piece(self):
        self.start(self.pair())
        status, out = self.chat("gpt-x", temperature=.5, tools=[{"x": "é"}])
        self.assertEqual((status, out["choices"][0]["message"]["content"], out["model"]), (200, "one two three", "a:1b"))
        self.assertEqual((self.heads["X-Spark-Model"], self.heads["X-Spark-Machine"]), ("a:1b", "Desk"))
        b = self.question()[3]
        self.assertEqual((b["model"], b["temperature"], b["tools"]), ("a:1b", .5, [{"x": "é"}]))          # everything else goes through as it came
        wait(lambda: self.c.answered == 1)                   # counted just after the app has it

    def test_a_stream_arrives_word_by_word(self):
        self.start(self.pair(speed=3))
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        self.addCleanup(conn.close)
        conn.request("POST", "/v1/chat/completions", json.dumps({"stream": True, "messages": []}))
        r, times = conn.getresponse(), []
        while True:
            line = r.readline()
            if not line:
                break
            if line.startswith(b"data:"):
                times.append(time.monotonic())
        self.assertEqual((r.headers["Content-Type"], len(times)), ("text/event-stream", 5))
        self.assertGreater(times[-1] - times[0], .4)

    def test_the_model_stops_when_the_app_hangs_up(self):
        m = self.machine("Desk", {"a": GB}, ["a"], says="word " * 400, speed=1)
        self.start(self.cluster({"machines": [{"name": "Desk", "url": m.url, "kind": "ollama"}], "profiles": [{"name": "A", "machine": "Desk", "model": "a"}], "active": "A"}))
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        conn.request("POST", "/v1/chat/completions", json.dumps({"stream": True}))
        r = conn.getresponse()
        r.readline()
        self.assertEqual(m.busy, 1)
        r.close()
        conn.close()
        wait(lambda: m.busy == 0 and self.c.busy.get("A") == 0, "the model to stop", 6)
        self.assertEqual(self.c.answered, 0)

    def test_a_question_during_a_change_waits(self):
        self.start(self.pair(speed=4))
        self.do("switch", {"profile": "B"})
        got = []
        t = threading.Thread(target=lambda: got.append(self.chat()))
        t.start()
        t.join(15)
        self.assertEqual((got[0][0], got[0][1]["model"]), (200, "b:1b"))

    def test_errors_look_like_openai(self):
        self.start(self.pair())
        self.c.c["profiles"][0]["model"] = "gone"
        self.assertEqual(self.chat()[0], 404)                # the engine's own error, passed on
        self.desk.srv.shutdown()
        self.desk.srv.server_close()
        status, out = self.chat()
        self.assertEqual((status, out["error"]["type"]), (502, "spark_switch"))
        self.assertIn("nothing answers", out["error"]["message"])
        self.c.active = None
        status, out = self.chat()
        self.assertEqual((status, self.heads["Retry-After"]), (503, "5"))
        self.assertEqual(self.ask("POST", "/v1/embeddings", {})[0], 404)
        self.assertEqual(self.ask("POST", "/v1/chat/completions", "{nope")[0], 400)
        self.assertEqual(self.ask("POST", "/v1/chat/completions", "[]")[0], 400)


class Doors(Case):
    def test_other_websites_and_strange_names(self):
        self.start(self.pair(), names=["Box.local"])
        self.assertEqual(self.ask("GET", "/api/state", Host="evil.example.com")[0], 403)
        self.assertEqual(self.ask("GET", "/api/state", Host="8.8.8.8")[0], 403)          # privacy-gate: ok a public DNS service everybody knows, to be refused
        self.assertEqual(self.ask("GET", "/v1/models", Origin="http://evil.example.com")[0], 403)
        self.assertEqual(self.ask("GET", "/v1/models", Sec_Fetch_Site="cross-site", Sec_Fetch_Mode="no-cors")[0], 403)
        self.assertEqual(self.ask("POST", "/api/switch", {"profile": "B"})[0], 403)          # without the page's own header
        self.assertEqual(self.ask("GET", "/", Host="box.local")[0], 200)
        self.assertIsNone(self.c.job)

    def test_other_devices_need_the_key(self):
        self.start(self.pair(), key="k" * 40)
        away = {"Host": "192.168.1.50:%d" % self.port}       # not one of the names of this very computer
        self.assertEqual(self.ask("GET", "/v1/models", **away)[0], 401)
        self.assertEqual(self.ask("GET", "/api/state", **away)[0], 401)
        self.assertEqual(self.ask("GET", "/v1/models", Authorization="Bearer nope", **away)[0], 401)
        self.assertEqual(self.ask("GET", "/v1/models", Authorization="Bearer " + "k" * 40, **away)[0], 200)
        self.assertEqual(self.ask("POST", "/api/pair", {"key": "x"}, X_Spark="1", **away)[0], 401)
        self.assertEqual(self.ask("POST", "/api/pair", {"key": "k" * 40}, X_Spark="1", **away)[0], 200)
        cookie = self.heads["Set-Cookie"]
        self.assertIn("HttpOnly; SameSite=Strict", cookie)
        cookie = cookie.split(";")[0]
        status, out = self.ask("GET", "/api/state", Cookie=cookie, **away)
        self.assertEqual((status, "lan_key" in json.loads(out)), (200, False))
        self.assertEqual(self.ask("POST", "/api/setup", {}, X_Spark="1", Cookie=cookie, **away)[0], 403)
        self.assertEqual(self.ask("POST", "/api/find", {}, X_Spark="1", Cookie=cookie, **away)[0], 403)

    def test_files(self):
        self.start(self.pair())
        for path, code in (("/", 200), ("/app.js", 200), ("/setup.js", 200), ("/switch.css", 200), ("/glass.css", 200), ("/icon.svg", 200), ("/../config.py", 404), ("/%2e%2e/config.py", 404), ("/%00", 404), ("/nope", 404), ("/api/nope", 404), ("/" + "a" * 300, 404), ("/" + "a/" * 3000, 404)):
            self.assertEqual(self.ask("GET", path)[0], code, path[:60])
        self.assertEqual(self.ask("GET", "http://[x/", Host="localhost")[0], 400)
        self.ask("GET", "/")
        self.assertIn("default-src 'self'", self.heads["Content-Security-Policy"])

    def test_keys_never_reach_the_page(self):
        c = self.pair()
        c.c["machines"][0]["key"] = c.c["machines"][0]["stats_key"] = "very-secret"
        self.start(c)
        self.seen()
        self.assertNotIn(b"very-secret", self.ask("GET", "/api/state")[1])
        self.chat()
        self.assertEqual(self.question()[2]["Authorization"], "Bearer very-secret")

    def test_the_meters_helper(self):
        srv = web.reserve(0, False)
        srv.RequestHandlerClass = web.meters("m" * 40, {"localhost"})
        self.port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, args=(.05,), daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.assertEqual(self.ask("GET", "/stats")[0], 401)
        status, out = self.ask("GET", "/stats", Authorization="Bearer " + "m" * 40)
        self.assertEqual((status, set(json.loads(out))), (200, {"gpus", "memory"}))
        self.assertEqual(self.ask("GET", "/api/state", Authorization="Bearer " + "m" * 40)[0], 404)

    def test_the_key_is_kept(self):
        f = self.folder() / "switch" / "key"
        key = web.kept_key(f)
        self.assertEqual((len(key), web.kept_key(f)), (43, key))



class Key(unittest.TestCase):
    def test_an_empty_key_file_gets_a_new_key(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "switch" / "key"
            key = web.kept_key(f)
            self.assertEqual(web.kept_key(f), key)
            for left in ("", "abc"):                         # what a full disk or a crash can leave behind
                f.write_text(left)
                self.assertGreaterEqual(len(web.kept_key(f)), 32)


if __name__ == "__main__":
    unittest.main()
