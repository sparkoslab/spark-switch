"""switch.yaml: reading, checking and writing it. No package needed.

This reads the plain part of YAML that a settings file uses: names, values, lists and comments, indented with spaces. Anything fancier
gets an error with the line number instead of a guess. What it writes is ordinary YAML that any other YAML reader understands."""
import json
import os
import re
import shutil
import sys
from pathlib import Path

from . import Problem, safe

TOP = """# Spark Switch settings. The app writes this file when you use Setup, and you can edit it by hand while the app is stopped.
# Comments you add yourself are lost the next time the app saves. The version before that is always in switch.yaml.bak.
"""


class ConfigError(Problem):
    pass


# ---- reading ----
def uncomment(s):
    quote, i = "", 0
    while i < len(s):
        c = s[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"'" and (i == 0 or s[i - 1] in " :-[{,"):
            quote = c
        elif c == "#" and (i == 0 or s[i - 1] == " "):
            return s[:i]
        i += 1
    return s


def scalar(s, n):
    if s[0] in '"[{':
        try:
            return json.loads(s)
        except ValueError:
            m = re.fullmatch(r"\[([^\[\]{}\"']+)\]", s)           # [CA, PZ], without quotes
            if m and all(w.strip() for w in m.group(1).split(",")):
                return [scalar(w.strip(), n) for w in m.group(1).split(",")]
            raise ConfigError("line %d: can't read %s" % (n, s)) from None
    if s[0] == "'":
        if len(s) < 2 or s[-1] != "'":
            raise ConfigError("line %d: a quote is missing" % n)
        return s[1:-1].replace("''", "'")
    if s[0] in "|>&*!%@`" or s.startswith(("- ", "? ")):
        raise ConfigError("line %d: put this value in quotes" % n)
    if s in ("true", "false", "null", "~"):
        return {"true": True, "false": False}.get(s)
    if re.fullmatch(r"-?(0|[1-9]\d*)", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


PAIR = re.compile(r"""("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^\s"'\-\[{#][^:]*?|-[^\s:][^:]*?)\s*:(?:\s+(.*))?$""")


def parse(text):
    lines = []
    for n, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        s = uncomment(raw).rstrip()
        if not s.strip() or s == "---":
            continue
        lead = s[:len(s) - len(s.lstrip())]
        if "\t" in lead:
            raise ConfigError("line %d: indent with spaces, not tabs" % n)
        lines.append((len(lead), s.strip(), n))
    if not lines:
        return {}
    value, rest = block(lines, 0, lines[0][0])
    if rest < len(lines):
        raise ConfigError("line %d: the indentation doesn't line up" % lines[rest][2])
    return value


def block(lines, i, indent):
    """The list or the group of names that starts at line i. Returns it and the first line after it."""
    if lines[i][1] == "-" or lines[i][1].startswith("- "):
        out = []
        while i < len(lines) and lines[i][0] == indent and (lines[i][1] == "-" or lines[i][1].startswith("- ")):
            _, s, n = lines[i]
            item = s[1:].strip()
            if not item:
                if i + 1 < len(lines) and lines[i + 1][0] > indent:
                    value, i = block(lines, i + 1, lines[i + 1][0])
                else:
                    value, i = None, i + 1
            elif item[0] not in "[{" and PAIR.match(item):     # "- name: x": a group whose first line shares the dash's line
                inner = indent + len(s) - len(item)
                lines[i] = (inner, item, n)
                value, i = block(lines, i, inner)
            else:
                value, i = scalar(item, n), i + 1
            out.append(value)
        return out, i
    out = {}
    while i < len(lines) and lines[i][0] == indent:
        _, s, n = lines[i]
        m = PAIR.match(s)
        if not m:
            raise ConfigError('line %d: expected "name: value"' % n)
        key = m.group(1) if m.group(1)[0] not in "\"'" else scalar(m.group(1), n)
        if key in out:
            raise ConfigError('line %d: "%s" is there twice' % (n, key))
        if m.group(2):
            out[key], i = scalar(m.group(2).strip(), n), i + 1
            continue
        i += 1
        deeper = i < len(lines) and (lines[i][0] > indent or lines[i][0] == indent and lines[i][1].startswith("- "))
        if deeper:
            out[key], i = block(lines, i, lines[i][0])
        else:
            out[key] = None
    return out, i


# ---- writing ----
def dump(value, indent=0):
    pad, out = "  " * indent, []
    name = lambda k: k if re.fullmatch(r"[A-Za-z_]\w*", k) and k.lower() not in ("true", "false", "null", "yes", "no", "on", "off", "y", "n") else quote(k)      # noqa: E731
    pairs = value.items() if isinstance(value, dict) else [(None, v) for v in value]
    for k, v in pairs:
        head = pad + ("- " if k is None else name(k) + ":")
        if isinstance(v, (dict, list)) and v:
            inner = dump(v, indent + 1)
            out.append(head + inner[len(pad) + 2:] if k is None else head + "\n" + inner)
        else:
            out.append(head + (" " if k is not None else "") + (quote(v) if isinstance(v, str) else json.dumps(v)) + "\n")
    return "".join(out)


def quote(s):
    """JSON's quoting is also YAML's, as long as the few characters YAML doesn't allow are escaped."""
    return re.sub("[\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff\ud800-\udfff]", lambda m: "\\u%04x" % ord(m.group()), json.dumps(s, ensure_ascii=False))


def write(path, text):
    """All or nothing, readable only by you. The file before this one is kept as .bak."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(path.name + ".new")
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    os.replace(new, path)


# ---- the settings themselves ----
STABLE = "spark"                                             # the model name that always means "whatever is switched on"
KINDS = ("ollama", "openai")


def label(v, what, most=60):
    v = str(v).strip() if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""
    if not v or not v.isprintable() or most and len(v) > most:                     # 60 is what fits on a card; a model's name is as long as its engine makes it
        raise ConfigError("%s needs a name%s" % (what, " of 1 to %d letters" % most if most else ""))
    return v


def address(v, name):
    try:
        safe.split(v)
    except safe.NoAnswer as e:
        raise ConfigError('"%s": %s' % (name, e)) from None
    return re.sub(r"/v1$", "", v.rstrip("/"))                # people copy the address with or without /v1


def secret(v, name):
    if v in (None, ""):
        return ""
    if not isinstance(v, str) or not v.isascii() or not v.isprintable():
        raise ConfigError('"%s": a key is one line of plain letters and digits' % name)
    return v


def command(v, name, which):
    if v is None:
        return None
    if not isinstance(v, list) or not v or not all(isinstance(a, str) for a in v) or not v[0] or any("\0" in a for a in v):
        raise ConfigError('"%s": %s should be a list, like ["docker", "start", "my-model"]. Each part is handed over as it is; there is no shell' % (name, which))
    return v


def entries(c, name, allowed, needed):
    v = c.get(name) or []
    if not isinstance(v, list) or not all(isinstance(e, dict) for e in v):
        raise ConfigError("%s: should be a list, each entry starting with a dash" % name)
    for i, e in enumerate(v, 1):
        if set(e) - set(allowed) or not set(needed) <= set(e):
            raise ConfigError("%s, entry %d: has %s, and can have %s" % (name, i, ", ".join(needed), ", ".join(a for a in allowed if a not in needed)))
    return v


def check(c):
    """The settings, tidied. Raises ConfigError in words that say which entry is wrong."""
    if not isinstance(c, dict) or set(c) - {"machines", "profiles", "active"}:
        raise ConfigError("switch.yaml should look like switch.example.yaml: machines, profiles and active")
    out, seen = {"machines": [], "profiles": [], "active": None}, set()
    for e in entries(c, "machines", ("name", "url", "kind", "key", "stats", "stats_key"), ("name", "url")):
        name = label(e["name"], "a machine")
        if name.lower() in seen:
            raise ConfigError('There is already a machine called "%s"' % name)
        seen.add(name.lower())
        if e.get("kind", "openai") not in KINDS:
            raise ConfigError('"%s": kind is ollama, or openai for llama.cpp, vLLM, LM Studio and others like them' % name)
        stats = e.get("stats") or ""
        out["machines"].append({"name": name, "url": address(e["url"], name), "kind": e.get("kind", "openai"), "key": secret(e.get("key"), name), "stats": stats if stats in ("", "here") else address(stats, name), "stats_key": secret(e.get("stats_key"), name)})
    machines, seen = {m["name"] for m in out["machines"]}, {STABLE}
    for e in entries(c, "profiles", ("name", "machine", "model", "also", "url", "kind", "start", "stop"), ("name", "machine")):
        name = label(e["name"], "a profile")
        if name.lower() in seen:
            raise ConfigError('"%s" is the name that always means the active model. Pick another' % STABLE if name.lower() == STABLE else 'There is already a profile called "%s"' % name)
        seen.add(name.lower())
        also = e.get("also") or []
        if not isinstance(also, list) or not {e["machine"], *map(str, also)} <= machines:
            raise ConfigError('"%s": machine and also should be names from the list of machines' % name)
        p = {"name": name, "machine": e["machine"], "also": [a for a in dict.fromkeys(also) if a != e["machine"]], "model": label(e["model"], '"%s": the model' % name, None) if e.get("model") not in (None, "") else "",
             "url": address(e["url"], name) if e.get("url") else "", "kind": e.get("kind") or "", "start": command(e.get("start"), name, "start"), "stop": command(e.get("stop"), name, "stop")}
        if p["kind"] not in ("", *KINDS):
            raise ConfigError('"%s": kind is ollama or openai' % name)
        if not p["model"] and (p["kind"] or next(m["kind"] for m in out["machines"] if m["name"] == p["machine"])) == "ollama":
            raise ConfigError('"%s": Ollama needs to know which model' % name)
        out["profiles"].append(p)
    out["active"] = next((p["name"] for p in out["profiles"] if p["name"] == c.get("active")), None)
    if c.get("active") and not out["active"]:
        raise ConfigError("active: there is no profile called %s" % c["active"])
    return out


def only_mine(path):
    """This file decides which programs can be started, so nobody else may be able to change it."""
    if sys.platform == "win32":
        return
    s = path.stat()
    if s.st_uid not in (os.getuid(), 0):
        raise ConfigError("it belongs to another user. Make your own copy")
    private_group = sys.platform.startswith("linux") and s.st_gid == s.st_uid        # most Linux systems give every user a group of their own
    if s.st_mode & 0o002 or s.st_mode & 0o020 and not private_group:
        raise ConfigError("other users can change it. Run: chmod 600 %s" % path)


def read(path):
    path = Path(path)
    if not path.exists():
        return check({})
    only_mine(path)
    try:
        return check(parse(path.read_text(encoding="utf-8")))
    except (UnicodeDecodeError, OSError):
        raise ConfigError("it can't be read as text") from None


def save(path, c):
    """Only what is set, so the file stays short enough to read."""
    lean = {"machines": [{k: v for k, v in m.items() if v not in ("", None)} for m in c["machines"]], "profiles": [{k: v for k, v in p.items() if v not in ("", None, [])} for p in c["profiles"]], "active": c["active"]}
    write(path, TOP + dump(lean))
