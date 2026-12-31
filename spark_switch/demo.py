"""Two made-up machines. They are small web servers on this computer that answer like Ollama and like the meters helper would, so the demo
goes through the same code as your real machines. No model runs: loading is a pause, answers are one written sentence, meters are invented."""
import json
import math
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer

GB = 10 ** 9
MACHINES = {"Desk": {"gpu": "Made-up GPU 32 GB", "vram": 32 * GB, "ram": 64 * GB, "models": {"everyday:14b": 11 * GB, "coder:30b": 21 * GB, "thinker:120b": 30 * GB}},
            "Closet": {"gpu": "Made-up GPU 48 GB", "vram": 48 * GB, "ram": 128 * GB, "models": {"tiny:4b": 4 * GB, "pictures:27b": 19 * GB}}}
PROFILES = [{"name": "Everyday", "machine": "Desk", "model": "everyday:14b"}, {"name": "Coding", "machine": "Desk", "model": "coder:30b"}, {"name": "Deep thinking", "machine": "Desk", "also": ["Closet"], "model": "thinker:120b"}, {"name": "Small and quick", "machine": "Closet", "model": "tiny:4b"}]


class Machine:
    """One pretend machine. `speed` 0 loads at once, for the tests."""

    def __init__(self, name, spec, loaded=(), speed=1.0, says=None):
        self.name, self.spec, self.on, self.speed, self.busy, self.began, self.asked = name, spec, dict.fromkeys(loaded, True), speed, 0, time.time(), []
        self.says, self.partner = says, None           # partner: how much of a model on another machine lies here
        box = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True

            def log_message(self, *a):
                pass

            def json(self, out, code=200):
                b = json.dumps(out).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                box.asked.append(("GET", self.path, dict(self.headers), None))
                have = box.spec["models"]
                self.json({"/api/tags": {"models": [{"name": n, "size": s} for n, s in have.items()]}, "/api/ps": {"models": [{"name": n, "size": have[n]} for n in box.on]},
                           "/v1/models": {"data": [{"id": n} for n in have]}, "/stats": box.stats()}.get(self.path, {"error": "not found"}), 200 if self.path in ("/api/tags", "/api/ps", "/v1/models", "/stats") else 404)

            def do_POST(self):
                b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                box.asked.append(("POST", self.path, dict(self.headers), b))
                name = b.get("model")
                if name not in box.spec["models"]:
                    return self.json({"error": {"message": "model '%s' not found" % name}}, 404)
                if self.path == "/api/generate":
                    if b.get("keep_alive") == 0:
                        box.on.pop(name, None)
                    elif name not in box.on:
                        box.wait(box.spec["models"][name] / GB / 8)
                        box.on = {name: True}
                    return self.json({"done": True})
                box.busy += 1
                try:
                    box.answer(self, name, b)
                except OSError:
                    self.close_connection = True
                finally:
                    box.busy -= 1

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def server_bind(self):
                TCPServer.server_bind(self)
                self.server_name, self.server_port = "localhost", self.server_address[1]
        self.srv = Server(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, args=(.05,), daemon=True).start()

    def wait(self, seconds):
        time.sleep(seconds * self.speed)

    def answer(self, h, name, b):
        words = (self.says or "This sentence was written by a person for the demo. %s on %s didn't think about your question, because no model is running." % (name, self.name)).split(" ")
        made = {"id": "demo", "created": int(time.time()), "model": name}
        if not b.get("stream"):
            self.wait(1)
            return h.json({**made, "object": "chat.completion", "choices": [{"index": 0, "message": {"role": "assistant", "content": " ".join(words)}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 0, "completion_tokens": len(words), "total_tokens": len(words)}})
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream")
        h.send_header("Transfer-Encoding", "chunked")
        h.end_headers()
        for i, w in enumerate([*words, None]):
            piece = {**made, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"content": (" " if i else "") + w} if w is not None else {}, "finish_reason": None if w is not None else "stop"}]}
            self.send(h, "data: %s\n\n" % json.dumps(piece))
            self.wait(.06)
        self.send(h, "data: [DONE]\n\n")
        h.wfile.write(b"0\r\n\r\n")

    @staticmethod
    def send(h, text):
        h.wfile.write(b"%x\r\n%s\r\n" % (len(text.encode()), text.encode()))
        h.wfile.flush()

    def stats(self):
        t, on = time.time() - self.began, sum(self.spec["models"][n] for n in self.on) + (self.partner() if self.partner else 0)
        wave = (math.sin(t / 5) + math.sin(t / 2.3)) / 2
        busy = round(88 + 8 * wave) if self.busy else round(max(0, 4 + 4 * wave)) if on else 0
        return {"gpus": [{"name": self.spec["gpu"], "busy": busy, "used": round(.6 * GB + on * 1.04), "total": self.spec["vram"], "temp": round(38 + busy / 3 + 2 * wave), "watts": round(24 + busy * 2.6)}],
                "memory": {"used": round(self.spec["ram"] * (.21 + .01 * wave)), "total": self.spec["ram"]}}


def build():
    """(settings, machines)"""
    desk, closet = Machine("Desk", MACHINES["Desk"], ["everyday:14b"]), Machine("Closet", MACHINES["Closet"], ["tiny:4b"])
    closet.partner = lambda: 30 * GB if "thinker:120b" in desk.on else 0
    return {"machines": [{"name": m.name, "url": m.url, "kind": "ollama", "stats": m.url} for m in (desk, closet)], "profiles": PROFILES, "active": "Everyday"}, (desk, closet)
