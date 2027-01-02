"""What Spark Switch does with the answers of a real Ollama and a real llama.cpp (see recorded.py). Most tests here stand for something that
went wrong with them, and a few for what already worked."""
import json
import unittest

from .helpers import Case
from .recorded import REAL, Engine
from .test_cluster import port


class Real(Case):
    def desk(self, e, cpp=None, url=None):
        machines = [{"name": "Desk", "url": url or e.url, "kind": "ollama"}] + ([{"name": "Cpp", "url": cpp.url}] if cpp else [])
        c = self.cluster({"machines": machines, "profiles": [{"name": "Qwen", "machine": "Desk", "model": "qwen3:0.6b"}, {"name": "Llama", "machine": "Desk", "model": "llama3.2:1b"}] + ([{"name": "Cpp", "machine": "Cpp"}] if cpp else []), "active": "Qwen"})
        self.start(c)
        return c

    def test_switching(self):
        cpp = Engine(self, "llama completions", llama=True)
        e = Engine(self, "ollama thinking")
        c = self.desk(e, cpp)
        for name in ("Llama", "Cpp", "Qwen"):
            c.switch(name)
            self.assertEqual((self.settled(), c.trouble), (name, ""))
        self.assertEqual([b for p, b in e.asked if p == "/api/generate"][:2], [{"model": "qwen3:0.6b", "keep_alive": 0}, {"model": "llama3.2:1b", "keep_alive": -1}])

    def test_every_address_an_app_may_use(self):
        """OpenAI's own Python program asks /v1/responses these days, and old ones /v1/completions. Both engines answer them; Spark Switch said 404."""
        for path, body, name in (("/v1/chat/completions", {"messages": []}, "ollama thinking"), ("/v1/responses", {"input": "Say hi."}, "ollama responses"), ("/v1/completions", {"prompt": "Two"}, "ollama completions")):
            e = Engine(self, name)
            self.desk(e)
            status, out = self.ask("POST", path, {"model": "spark", **body})
            self.assertEqual((status, out.decode()), (200, REAL[name]["body"]))
            self.assertEqual(e.asked[-1], (path, {"model": "qwen3:0.6b", **body}))
        status, out = self.ask("POST", "/v1/embeddings", {})
        self.assertEqual(status, 404)
        self.assertIn("/v1/responses", json.loads(out)["error"]["message"])

    def test_one_model_by_name(self):
        self.desk(Engine(self, "ollama thinking"))
        self.assertEqual(json.loads(self.ask("GET", "/v1/models/spark")[1])["id"], "spark")
        self.assertEqual(self.ask("GET", "/v1/models/nothing")[0], 404)

    def test_a_stream_comes_through_untouched(self):
        self.desk(Engine(self, "ollama quiet stream"))
        status, out = self.chat(stream=True)
        self.assertEqual((status, out.decode(), self.heads["Content-Type"]), (200, REAL["ollama quiet stream"]["body"], "text/event-stream"))

    def test_a_change_while_ollama_is_off(self):
        """It used to forget the model, and every app got an error until somebody pressed a button, also when Ollama was back."""
        at = port()
        c = self.desk(None, url="http://127.0.0.1:%d" % at)
        c.switch("Llama")
        self.assertEqual(self.settled(), "Qwen")
        self.assertEqual(c.trouble, "Llama didn't start: nothing answers at 127.0.0.1:%d. Qwen stays picked, and answers when it is back" % at)
        status, out = self.chat()
        self.assertEqual((status, out["error"]["message"]), (502, "Desk: nothing answers at 127.0.0.1:%d. Is Ollama running there? Start it and ask again" % at))
        Engine(self, "ollama thinking", port=at)
        self.assertEqual(self.chat()[0], 200)                # nobody had to press anything

    def test_it_dies_before_it_answers(self):
        self.desk(Engine(self, "ollama thinking", cut=0))
        status, out = self.chat()
        self.assertEqual((status, out["error"]["message"]), (502, "Desk stopped before it answered. Is Ollama still running there? Ask again when it is"))

    def test_a_model_that_is_gone(self):
        self.desk(Engine(self, "ollama no such model"))
        status, out = self.chat()
        self.assertEqual((status, out["error"]["message"]), (404, "model 'nosuch:7b' not found"))


if __name__ == "__main__":
    unittest.main()
