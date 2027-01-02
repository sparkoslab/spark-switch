"""Hands an app's question to the machine that has the model, and the answer back, piece by piece as it is written."""
import http.client
import json
import select
import socket
import threading

from . import safe
from .cluster import Stopped


PATHS = ("/v1/chat/completions", "/v1/responses", "/v1/completions")          # what most apps use, what OpenAI's newest programs use, and what old ones use


def is_gone(sock):
    """Has the app hung up? It only looks; nothing is taken from the line."""
    try:
        return bool(select.select([sock], [], [], 0)[0]) and sock.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


def forward(cluster, handler, path, body):
    """Answers one POST, in the engine's own words. `handler` is the web server's request. Every address in PATHS names its model the same way."""
    app = handler.connection
    t = cluster.target(body.get("model"), lambda: is_gone(app))
    fine, over, conn = False, threading.Event(), None
    try:
        try:
            cluster.fill_in(t)
            conn = safe.connection(t["url"])
        except safe.NotLocal:
            raise
        except safe.NoAnswer as e:
            raise safe.NoAnswer("%s: %s. Is %s running there? Start it and ask again" % (t["machine"], e, "Ollama" if t["kind"] == "ollama" else "its engine")) from None
        conn.sock.settimeout(None)                           # a big model may think for a long time before its first word
        line = conn.sock

        def listen():                                        # when the app hangs up, the model can stop too
            while not over.wait(.5):
                if is_gone(app):
                    try:
                        line.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return
        threading.Thread(target=listen, daemon=True).start()
        head = {"Content-Type": "application/json", "Accept": handler.headers.get("Accept") or "*/*", "Connection": "close", **({"Authorization": "Bearer " + t["key"]} if t["key"] else {})}
        try:
            conn.request("POST", safe.split(t["url"])[0].path.rstrip("/") + path, json.dumps({**body, "model": t["model"]}), head)
            r = conn.getresponse()
        except (OSError, http.client.HTTPException):
            if is_gone(app):
                raise Stopped from None
            raise safe.NoAnswer("%s stopped before it answered. Is %s still running there? Ask again when it is" % (t["machine"], "Ollama" if t["kind"] == "ollama" else "its engine")) from None
        size = r.headers.get("Content-Length")
        handler.send_response(r.status)
        for k, v in (("Content-Type", r.headers.get("Content-Type") or "application/json"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("X-Spark-Model", plain(t["model"])), ("X-Spark-Machine", plain(t["machine"])),
                     ("Content-Length", size) if size else ("Transfer-Encoding", "chunked") if handler.request_version != "HTTP/1.0" else ("Connection", "close")):
            handler.send_header(k, v)
        handler.end_headers()
        whole = False
        try:
            while True:
                piece = r.read1(65536)
                if not piece:
                    whole = not r.length                     # with a length: did all of it come?
                    break
                handler.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece) if not size and handler.request_version != "HTTP/1.0" else piece)
        except (OSError, http.client.HTTPException, ValueError):
            pass
        if whole and not size and handler.request_version != "HTTP/1.0":
            handler.wfile.write(b"0\r\n\r\n")
        if not whole or handler.request_version == "HTTP/1.0":
            handler.close_connection = True                  # a cut answer must look cut, not finished
        fine = whole and 200 <= r.status < 300
    finally:
        over.set()
        if conn:
            conn.close()
        cluster.done(t, fine)


def plain(text):
    """A header can only carry simple letters."""
    return text.encode("ascii", "replace").decode().replace("\r", " ").replace("\n", " ")
