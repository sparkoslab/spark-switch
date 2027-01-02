"""Real answers of real engines, played back: recorded on January 2, 2027 from Ollama 0.40.26 and llama.cpp b10358 with small models on a
processor (qwen3:0.6b, llama3.2:1b, gemma3:270m). Nothing in real_answers.json was written by hand, so these tests need no engine."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer

REAL = json.loads((Path(__file__).parent / "real_answers.json").read_text(encoding="utf-8"))


def http_bind(self):                                         # asks for no computer name: that can take half a minute on a Mac
    TCPServer.server_bind(self)
    self.server_name, self.server_port = self.server_address[:2]


class Engine:
    """say: names of recorded answers to questions, in the order they are given; the last one is repeated. cut: bytes after which it dies."""

    def __init__(self, test, *say, llama=False, loading=0, cut=None, hold=None, port=0):
        self.asked, self.say, self.loaded, self.loading, self.gone = [], list(say), False, loading, threading.Event()
        me = self
        pages = {"/v1/models": "llama models", "/props": "llama props"} if llama else {"/v1/models": "ollama models", "/api/tags": "ollama tags"}

        class H(BaseHTTPRequestHandler):
            def play(self, name, cut=None):
                a = REAL[name]
                raw = a["body"].encode()
                self.send_response(a["status"])
                self.send_header("Content-Type", a["type"])
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw[:cut])

            def do_GET(self):
                if me.loading:
                    me.loading -= 1
                    return self.play("llama loading")
                if self.path == "/api/ps" and not llama:
                    return self.play("ollama loaded" if me.loaded else "ollama nothing loaded")
                self.play(pages.get(self.path, "llama ps"))

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                me.asked.append((self.path, body))
                if self.path == "/api/generate":
                    me.loaded = body.get("keep_alive") != 0
                    return self.play("ollama load")
                if hold:                                     # a model at work: nothing comes until somebody hangs up
                    hold.set()
                    self.connection.settimeout(20)
                    if not self.connection.recv(1):
                        me.gone.set()
                    return
                if cut == 0:
                    return self.connection.shutdown(2)
                self.play(me.say.pop(0) if len(me.say) > 1 else me.say[0], cut)

            def log_message(self, *a):
                pass

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            server_bind = http_bind

            def handle_error(self, *a):
                pass
        self.srv = Server(("127.0.0.1", port), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, args=(.05,), daemon=True).start()
        test.addCleanup(self.off)

    def off(self):
        self.srv.shutdown()
        self.srv.server_close()

    def chats(self):
        return [b for p, b in self.asked if p.startswith("/v1/")]
