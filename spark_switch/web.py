"""The small web server this app runs on. Plain Python, nothing to install.

Two kinds of visitors:
- apps, under /v1, speaking the language of the OpenAI API: /v1/models, /v1/chat/completions, /v1/responses and /v1/completions
- the page, under / and /api

Safe by default:
- it only listens on this computer (127.0.0.1) unless you start it with --lan
- with --lan every other device needs the key, as its "API key" or in the link for the page, and only home network addresses are answered at all
- a request that comes from another website is refused, and so is one that arrives under a strange host name (DNS rebinding)
- machines and profiles can only be changed on this computer itself, and commands only in the settings file
"""
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer

from . import Problem, proxy, stats
from .cluster import Stopped
from .safe import is_local

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; connect-src 'self'; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
MIME = {".js": "text/javascript", ".css": "text/css", ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml"}
COOKIE = "spark_switch_key"                                  # browsers share cookies between ports, so every Spark app needs its own name
BIGGEST = 256 * 1024 * 1024                                  # bytes of one question. It has to fit in this computer's memory while it is passed on; this is room for a few dozen photos
WEB = Path(__file__).resolve().parent / "web"


class Site:
    def __init__(self, cluster):
        self.cluster, self.key, self.hosts, self.address, self.port = cluster, None, {"localhost"}, None, 0


def handler_for(app, hosts, key):
    """What every Spark Switch server has in common: who may come in, and how an answer looks."""
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version, sys_version = "Spark Switch", ""
        disable_nagle_algorithm = True                       # a word goes out when it is there, not when there are more
        timeout = 60                                         # seconds a line may sit there unused, or an app may not take what we send

        def log_message(self, *a):
            pass

        def send(self, code, body, mime, extra=()):
            self.send_response(code)
            for k, v in (("Content-Type", mime), ("Content-Length", str(len(body))), ("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                         ("Cross-Origin-Resource-Policy", "same-origin"), ("Cache-Control", "no-store"), *extra):
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def json(self, out, code=200, extra=()):
            self.send(code, json.dumps(out).encode(), "application/json", extra)

        def fail(self, code, text):
            self.close_connection = True
            openai = self.path.startswith("/v1")             # apps look for the reason in the place OpenAI puts it
            self.json({"error": {"message": text, "type": "spark_switch", "param": None, "code": code} if openai else text}, code, [("Retry-After", "5")] if code == 503 else ())

        def host_ok(self, host):
            m = re.fullmatch(r"(\[[0-9a-fA-F:.]+\]|[\w.-]+)(?::\d{1,5})?", host or "")
            if not m:
                return False
            name = m.group(1).strip("[]").lower()
            try:
                return name in hosts() or is_local(name)
            except ValueError:
                return False

        def allowed(self):
            """False: an answer was already sent."""
            if not is_local(self.client_address[0]):
                return self.fail(403, "only your home network may use this")
            host = self.headers.get("Host")
            if not self.host_ok(host):
                return self.fail(403, "unknown host name; add it with --host-name")
            origin = self.headers.get("Origin")
            if origin is not None and origin.lower() != "http://" + host.lower() or self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site") and self.headers.get("Sec-Fetch-Mode") != "navigate":
                return self.fail(403, "another website can't use this")
            return True

        def here(self):
            """Is this somebody at this very computer? A tunnel or proxy that runs here also arrives from 127.0.0.1, but under another name."""
            a = ipaddress.ip_address(self.client_address[0].split("%")[0])
            name = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
            return (getattr(a, "ipv4_mapped", None) or a).is_loopback and name in ("localhost", "127.0.0.1", "::1")

        def known(self):
            auth = re.fullmatch(r"(?i)bearer\s+(\S+)", self.headers.get("Authorization") or "")
            m = re.search(r"(?:^|;\s*)%s=([^;]+)" % COOKIE, self.headers.get("Cookie") or "")
            given = auth.group(1) if auth else m.group(1) if m else ""
            return bool(key()) and hmac.compare_digest(given.encode(), key().encode())

        def body(self):
            n = self.headers.get("Content-Length") or ""
            if not n.isdecimal() or self.headers.get("Transfer-Encoding"):
                raise Problem("the request doesn't say how long it is", 411)
            if int(n) > BIGGEST:
                raise Problem("that is too big", 413)
            try:
                out = json.loads(self.rfile.read(int(n)) or b"{}")
            except (ValueError, RecursionError):
                raise Problem("not JSON") from None
            if not isinstance(out, dict):
                raise Problem("expected a JSON object")
            return out

        def safely(self):
            try:
                if self.allowed():
                    try:
                        path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
                    except ValueError:                       # half an IPv6 address
                        raise Problem("bad address") from None
                    app(self, path)
            except Problem as e:
                self.fail(e.code, str(e))
            except (OSError, Stopped):                       # the app went away
                self.close_connection = True
            except Exception as e:                           # a bug must show up as an error, not as a hung request
                print("Error in %s: %r" % (self.path.split("?")[0], e), file=sys.stderr, flush=True)
                self.fail(500, "%s: %s" % (type(e).__name__, e))

        do_GET = do_HEAD = do_POST = safely

    return Handler


def page_file(path):
    """The file in the web folder, or None: outside it, not there, or a name no file can have (too long, or with a zero byte in it)."""
    try:
        f = (WEB / (path.lstrip("/") or "index.html")).resolve()
        return f if f.is_relative_to(WEB) and f.is_file() else None
    except (OSError, ValueError):
        return None


def make_handler(site):
    c = site.cluster

    def state(h):
        here = h.here()
        out = {**c.state(), "demo": c.demo, "here": here, "url": "http://localhost:%d/v1" % site.port if here else "http://%s/v1" % h.headers["Host"], "lan": site.address and site.address + "/v1", "file": "~/.spark-os/switch.yaml"}
        if here:
            out["lan_key"] = site.key
        return out

    actions = {"switch": lambda b: c.switch(b.get("profile")), "cancel": lambda b: c.cancel(), "hurry": lambda b: c.hurry()}
    owner = {"setup": c.setup, "find": lambda b: c.find(b.get("url"))}

    def app(h, path):
        read = h.command in ("GET", "HEAD")
        if path.startswith("/v1"):
            if not h.here() and not h.known():
                return h.fail(401, "this needs the key of Spark Switch as its API key. It is on the page, on the computer it runs on")
            if path == "/v1/models" and read:
                return h.json({"object": "list", "data": [{"id": n, "object": "model", "created": 0, "owned_by": "spark-switch"} for n in c.names()]})
            if path.startswith("/v1/models/") and read:
                name = path[len("/v1/models/"):]
                return h.json({"id": name, "object": "model", "created": 0, "owned_by": "spark-switch"}) if name in c.names() else h.fail(404, "there is no model called %s here" % name)
            if path in proxy.PATHS and not read:
                return proxy.forward(c, h, path, h.body())
            return h.fail(404, "Spark Switch has /v1/models (GET), and %s (POST)" % ", ".join(proxy.PATHS))
        if not read:
            if h.headers.get("X-Spark") != "1":
                return h.fail(403, "missing X-Spark header")
            b = h.body()
            if path == "/api/pair":
                if not site.key or not isinstance(b.get("key"), str) or not hmac.compare_digest(b["key"].encode(), site.key.encode()):
                    return h.fail(401, "That key isn't right. Open the link from the Spark Switch page again")
                return h.json({}, 200, [("Set-Cookie", "%s=%s; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000" % (COOKIE, site.key))])
            what = path[5:] if path.startswith("/api/") else ""
            if not h.here() and not h.known():
                return h.fail(401, "open the link from the Spark Switch page first")
            if what in owner and not h.here():
                return h.fail(403, "Settings can only be changed on the computer Spark Switch runs on")
            do = actions.get(what) or owner.get(what)
            if not do:
                return h.fail(404, "not found")
            return h.json({"done": do(b), "state": state(h)})
        if path == "/api/state":
            return h.json(state(h)) if h.here() or h.known() else h.fail(401, "open the link from the Spark Switch page first")
        f = page_file(path)
        if not f:
            return h.fail(404, "not found")
        h.send(200, f.read_bytes(), MIME.get(f.suffix, "application/octet-stream"))
    return handler_for(app, lambda: site.hosts, lambda: site.key)


def meters(key, hosts):
    """The helper for the other machines: it says how busy this computer is, and nothing else."""
    def app(h, path):
        if not h.known():
            return h.fail(401, "this needs its key")
        if path != "/stats" or h.command == "POST":
            return h.fail(404, "not found")
        h.json(stats.read())
    return handler_for(app, lambda: hosts, lambda: key)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"             # on Windows this would let two programs share a port
    request_queue_size = 128

    def server_bind(self):
        TCPServer.server_bind(self)                          # the usual one also asks the network for this computer's name, which can take seconds
        self.server_name, self.server_port = "localhost", self.server_address[1]

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):       # a cut line is everyday business
            super().handle_error(request, client_address)


def lan_address():
    """This computer's address on the home network. Nothing is sent: a UDP 'connect' only picks the network card."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def taken(port):
    """Is somebody already answering there? Asked first, because macOS and Windows sometimes let two programs share one port."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
        return True
    except (OSError, OverflowError):
        return False


def reserve(port, lan, extra=""):
    """The port, before anything else is opened or read."""
    other = port + 10000 if port < 55536 else port - 10000
    hint = "Try: python3 -m spark_switch %s--port %d" % (extra, other if 0 < other < 65536 else 18343)
    if port and taken(port):
        raise SystemExit("Port %d is already in use, maybe by another copy of Spark Switch. %s" % (port, hint))
    try:
        return Server(("0.0.0.0" if lan else "127.0.0.1", port), BaseHTTPRequestHandler)
    except (OSError, OverflowError) as e:
        raise SystemExit("Can't use port %d (%s). %s" % (port, getattr(e, "strerror", None) or e, hint)) from None


def kept_key(f):
    """The key in this file, made once and readable only by you. An empty or cut-off file (a full disk, a crash) gets a new key, because an
    empty key would let everybody in."""
    f = Path(f)
    key = f.read_text(errors="replace").strip() if f.exists() else ""
    if len(key) < 16:
        key, new = secrets.token_urlsafe(32), f.with_name(f.name + ".new")
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
            fh.write(key)
        os.replace(new, f)
    return key


def start(srv, site, key=None, names=()):
    site.port, site.key = srv.server_address[1], key
    site.hosts.update(n.lower() for n in names)
    srv.RequestHandlerClass = make_handler(site)
    print("Spark Switch is running. Open http://localhost:%d\nYour apps use    http://localhost:%d/v1    with the model name  spark" % (site.port, site.port), flush=True)
    if key:
        site.address = "http://%s:%d" % (lan_address(), site.port)
        print("On other devices  %s/v1    with the key  %s\nThe page there    %s/#%s" % (site.address, key, site.address, key), flush=True)
    return srv
