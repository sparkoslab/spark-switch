"""The one door every connection goes through. It only leads to your own network: the name is looked up once, every address it has is checked,
and the connection goes to the address that was checked. Redirects are never followed, so an answer can't lead outside either."""
import http.client
import ipaddress
import json
import socket
import ssl
import urllib.parse

from . import Problem

SHARED = ipaddress.ip_network("100.64.0.0/10")               # privacy-gate: ok the public name of a range, used by private overlay networks (WireGuard-style VPNs)


class NoAnswer(Problem):
    """The other side is off, refused, or answered strangely."""

    def __init__(self, text, status=0):
        super().__init__(text, 502)
        self.status = status


class NotLocal(NoAnswer):
    pass


def is_local(address):
    a = ipaddress.ip_address(address.split("%")[0])
    a = getattr(a, "ipv4_mapped", None) or a
    if a.is_unspecified or a.is_multicast:
        return False
    return a.is_private or a.is_loopback or a.is_link_local or (a.version == 4 and a in SHARED)


def split(url):
    try:
        u = urllib.parse.urlsplit(url if isinstance(url, str) else "")
        port = u.port
    except ValueError:
        u, port = None, None
    if not u or u.scheme not in ("http", "https") or not u.hostname or u.username is not None or u.query or u.fragment or not url.isascii() or any(c <= " " or c == "\x7f" for c in url):
        raise NoAnswer("needs an address like http://192.168.1.50:11434")
    return u, port or (443 if u.scheme == "https" else 80)


def connection(url, timeout=5):
    """An open connection to a checked address. The timeout is for connecting; set conn.sock.settimeout for what comes after."""
    u, port = split(url)
    try:
        found = list(dict.fromkeys(a[4][0] for a in socket.getaddrinfo(u.hostname, port, type=socket.SOCK_STREAM)))
    except (OSError, UnicodeError):
        raise NoAnswer("can't find %s on your network" % u.hostname) from None
    if not all(is_local(a) for a in found):
        raise NotLocal("%s is not on your home network, so Spark Switch won't talk to it" % u.hostname)
    error = None
    for address in found:                                    # "localhost" is often two addresses, and most programs listen on one
        try:
            sock = socket.create_connection((address, port), timeout=timeout)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)          # notices a machine that lost power in the middle of an answer
            break
        except OSError as e:
            error = e
    else:
        why = "" if isinstance(error, (ConnectionRefusedError, TimeoutError, socket.timeout)) else " (%s)" % (getattr(error, "strerror", None) or type(error).__name__)
        raise NoAnswer("nothing answers at %s:%d%s" % (u.hostname, port, why))
    conn = http.client.HTTPConnection(u.hostname, port, timeout=timeout)
    conn.auto_open = 0                                       # it may never look up the name again by itself
    try:
        conn.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=u.hostname) if u.scheme == "https" else sock
    except ssl.SSLCertVerificationError:
        raise NoAnswer("the certificate of %s can't be checked. At home, use its http:// address" % u.hostname) from None
    except OSError as e:
        raise NoAnswer("no secure connection to %s (%s)" % (u.hostname, e.strerror or e)) from None
    return conn


def ask(url, path, body=None, key="", timeout=5, hold=None):
    """One JSON question. hold: a list that gets the open connection, so that somebody else can cut it off."""
    conn = connection(url, min(timeout or 5, 5))
    if hold is not None:
        hold.append(conn)
    try:
        conn.sock.settimeout(timeout)
        head = {"Connection": "close", **({"Authorization": "Bearer " + key} if key else {}), **({"Content-Type": "application/json"} if body is not None else {})}
        conn.request("GET" if body is None else "POST", split(url)[0].path.rstrip("/") + path, None if body is None else json.dumps(body), head)
        r = conn.getresponse()
        raw = r.read()
        if not 200 <= r.status < 300:
            raise NoAnswer({401: "it wants a key", 403: "it refused", 404: "it has nothing at that address"}.get(r.status) or words(raw) or "it answered with error %d" % r.status, r.status)
        try:
            out = json.loads(raw)
        except (ValueError, RecursionError):
            out = None
        if not isinstance(out, dict):
            raise NoAnswer("it answered, but not with the data this app expects")
        return out
    except (TimeoutError, socket.timeout):
        raise NoAnswer("no answer") from None
    except (OSError, http.client.HTTPException, ValueError, AttributeError):          # the last two: it was cut off by somebody else
        raise NoAnswer("it went away before it answered") from None
    finally:
        conn.close()


def words(raw):
    """What an engine says went wrong, in its own words."""
    try:
        e = json.loads(raw)["error"]
        e = e["message"] if isinstance(e, dict) else e
        return " ".join(str(e).split())[:300]
    except (ValueError, KeyError, TypeError, RecursionError):
        return ""
