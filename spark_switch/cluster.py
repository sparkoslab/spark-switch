"""The machines, the profiles, and changing from one to the other.

A profile is one model on one machine (or spread over several: `also`). One profile is active: requests for the model name "spark", and for any
name nobody knows, go there. Changing works like this:

1. Does the new profile need a machine that another one is on? Then that one finishes the answers it is busy with and makes room. Requests
   that arrive meanwhile wait for the new model. If they share no machine, the old one keeps answering, and stays on.
2. The new one is loaded (Ollama), or started with its own command, or simply looked for when somebody else runs it.
3. If that fails, the old one is brought back, and the page says why."""
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from . import Problem, config, safe, stats

STABLE = config.STABLE
BUSY, CALM = 2, 30                                           # seconds between two looks at a machine: while somebody watches or something changes, and otherwise


class Stopped(Exception):
    pass


def same(a, b):
    """Ollama says "llama3:latest" where people write "llama3"."""
    return re.sub(":latest$", "", a) == re.sub(":latest$", "", b)


class Cluster:
    def __init__(self, folder, demo=None):
        """folder: where switch.yaml lives. demo: settings to use instead; then nothing is read or written."""
        self.folder, self.demo = Path(folder) if folder else None, demo is not None
        self.c = config.check(demo) if self.demo else config.read(self.path)
        self.lock = threading.RLock()
        self.news = threading.Condition(self.lock)           # something about the active profile changed
        self.active, self.job, self.trouble, self.children = self.c["active"], None, "", {}
        self.busy, self.answered, self.seen, self.watched, self.over = {}, 0, {}, 0, threading.Event()
        self.on = {self.active} - {None}                     # the profiles that are switched on, as far as we know. More than one, when they are on different machines
        self.real, self.turn = {}, 0                         # real: what an engine calls its model, for profiles that don't say

    @property
    def path(self):
        return self.folder / "switch.yaml"

    def profile(self, name):
        return next((p for p in self.c["profiles"] if p["name"] == name), None)

    def machine(self, name):
        return next(m for m in self.c["machines"] if m["name"] == name)

    def engine(self, p):
        """Where a profile's model answers: (address, kind, key)."""
        m = self.machine(p["machine"])
        return p["url"] or m["url"], p["kind"] or m["kind"], m["key"]

    # ---- looking ----
    def models(self, url, kind, key="", hold=None):
        """({"models": every model it could run, "loaded": [{"name", "bytes"}]})"""
        if kind == "ollama":
            tags = safe.ask(url, "/api/tags", key=key, hold=hold).get("models")
            if not isinstance(tags, list):
                raise safe.NoAnswer("it answered, but not like Ollama")
            names = [str(m.get("name")) for m in tags if isinstance(m, dict)]
            loaded = [{"name": str(m.get("name")), "bytes": m.get("size") if isinstance(m.get("size"), int) else None} for m in safe.ask(url, "/api/ps", key=key, hold=hold).get("models") or [] if isinstance(m, dict)]
            return {"models": names, "loaded": loaded}
        names = [str(m.get("id")) for m in safe.ask(url, "/v1/models", key=key, hold=hold).get("data") or [] if isinstance(m, dict)]
        return {"models": names, "loaded": [{"name": n, "bytes": None} for n in names] if len(names) == 1 else []}          # with several, it doesn't say which one is in memory

    def look(self, m):
        """One look at one machine. Its engine and its meters are two questions: either may be missing."""
        out = {"up": False, "says": "", "models": [], "loaded": [], "stats": None, "stats_says": ""}
        places = {(m["url"], m["kind"]): None}
        for p in self.c["profiles"]:
            if p["machine"] == m["name"] and p["url"]:
                places[self.engine(p)[:2]] = None
        for url, kind in places:
            try:
                got = self.models(url, kind, m["key"])
                out["up"] = True
                out["models"] += [n for n in got["models"] if n not in out["models"]]
                out["loaded"] += got["loaded"]
            except Problem as e:
                out["says"] = out["says"] or str(e)
        try:
            out["stats"] = stats.read() if m["stats"] == "here" else stats.tidy(safe.ask(m["stats"], "/stats", key=m["stats_key"])) if m["stats"] else None
        except Problem as e:
            out["stats_says"] = str(e)
        return out

    def watch(self):
        """Looks at every machine now and then, each in its own thread, so one that is off doesn't hold up the others."""
        def follow(m):
            while not self.over.is_set() and any(x is m for x in self.c["machines"]):
                turn, began = self.turn, time.monotonic()
                got = self.look(m)
                with self.news:
                    if any(x is m for x in self.c["machines"]):
                        self.seen[m["name"]] = got
                        self.news.notify_all()
                while self.turn == turn and time.monotonic() - began < (BUSY if self.job or time.monotonic() - self.watched < 15 else CALM):
                    if self.over.wait(.25):
                        return
        for m in self.c["machines"]:
            threading.Thread(target=follow, args=(m,), daemon=True).start()

    def refresh(self):
        self.turn += 1

    # ---- which model answers ----
    def target(self, wanted, gone=lambda: False):
        """The profile, address and real model name for the name an app asked for. Waits while the active model is being changed."""
        with self.news:
            while True:
                p = self.profile(wanted) if isinstance(wanted, str) else None
                if p is None and isinstance(wanted, str) and wanted.lower() != STABLE:
                    where = [m["name"] for m in self.c["machines"] if any(same(n, wanted) for n in self.seen.get(m["name"], {}).get("models", []))]
                    if where:
                        where.sort(key=lambda n: not any(same(x["name"], wanted) for x in self.seen[n]["loaded"]))
                        m = self.machine(where[0])
                        return self.hold({"name": "", "machine": m["name"], "model": wanted, "url": m["url"], "kind": m["kind"], "key": m["key"]})
                if p is None:
                    if self.job and self.job["frees"]:       # the old one is on its way out: wait for the new one
                        if gone():
                            raise Stopped
                        self.news.wait(.5)
                        continue
                    p = self.profile(self.active)
                    if p is None:
                        raise Problem(self.trouble or "No model is switched on. Pick one on the Spark Switch page", 503)
                url, kind, key = self.engine(p)
                return self.hold({"name": p["name"], "machine": p["machine"], "model": p["model"] or self.real.get(p["name"], ""), "url": url, "kind": kind, "key": key})

    def fill_in(self, t):
        """The model name of a profile that leaves it to its engine."""
        if not t["model"]:
            names = self.models(t["url"], t["kind"], t["key"])["models"]
            if not names:
                raise Problem("%s has no model loaded" % t["machine"], 503)
            t["model"] = self.real[t["name"]] = names[0]
        return t

    def hold(self, t):
        self.busy[t["name"]] = self.busy.get(t["name"], 0) + 1
        return t

    def done(self, t, fine):
        with self.news:
            self.busy[t["name"]] -= 1
            self.answered += bool(fine)
            self.news.notify_all()

    # ---- changing ----
    def switch(self, name):
        with self.news:
            p = self.profile(name)
            if not p:
                raise Problem("There is no profile with that name", 404)
            if self.job and self.job["to"] == name and not self.job["stop"].is_set():
                return
            before = self.job
            if before:
                self.halt(before)
            job = {"to": name, "from": self.active, "step": "waiting", "since": time.time(), "stop": threading.Event(), "now": threading.Event(), "frees": False, "cut": [], "ended": threading.Event()}
            self.trouble, self.job = "", job
            threading.Thread(target=self.work, args=(job, before), daemon=True).start()

    def halt(self, job):
        job["stop"].set()
        for conn in list(job["cut"]):                        # Ollama stops loading when nobody waits for it any more
            try:
                conn.sock.shutdown(2)
            except (OSError, AttributeError):
                pass
        self.news.notify_all()

    def cancel(self):
        with self.news:
            if self.job:
                self.halt(self.job)

    def hurry(self):
        with self.news:
            if self.job:
                self.job["now"].set()
                self.news.notify_all()

    def step(self, job, text):
        with self.news:
            if job["stop"].is_set():
                raise Stopped
            job["step"] = text
            self.refresh()
            self.news.notify_all()

    def work(self, job, before):
        if before:
            before["ended"].wait()
        with self.news:
            job["from"] = self.active
            new, old = self.profile(job["to"]), self.profile(self.active)
            needs = {new["machine"], *new["also"]}
            others = [p for p in self.c["profiles"] if p["name"] in self.on and p is not new and {p["machine"], *p["also"]} & needs]
            job["frees"] = not old or old in others
            self.news.notify_all()
        freed = False
        try:
            if others:
                self.step(job, "finishing")
                with self.news:
                    while any(self.busy.get(p["name"]) for p in others) and not job["now"].is_set() and not job["stop"].is_set():
                        self.news.wait(.5)
                self.step(job, "freeing")
            for p in others:
                freed = freed or p is old
                self.unload(p, job, new)
            self.clear(needs, new, job)
            self.step(job, "loading")
            self.load(new, job)
            with self.news:
                if job["stop"].is_set():
                    raise Stopped
                self.active, self.trouble = new["name"], ""
                self.on.add(new["name"])
                self.remember()
        except (Stopped, Problem) as e:
            says = "" if isinstance(e, Stopped) else "%s didn't start: %s." % (new["name"], str(e).rstrip("."))
            try:
                if job["step"] == "loading":
                    self.unload(new, None, old)              # it may be half loaded
            except Problem:
                pass
            with self.news:
                followed = self.job is not job               # somebody picked another one meanwhile, which goes first
                if freed and followed:
                    self.active = None
            if freed and not followed:
                job["step"], job["back"] = "going back", True
                try:
                    self.load(old, {"stop": threading.Event(), "cut": []})
                    self.on.add(old["name"])
                    says += " %s is back" % old["name"] if says else ""
                except Problem as x:
                    off = isinstance(x, safe.NoAnswer) and not x.status and not old["start"]
                    if off and says:                         # the whole engine is off, so nothing is lost: it answers again as soon as somebody starts it
                        says = "%s %s stays picked, and answers when it is back" % (says, old["name"])
                    else:
                        says = "%s %s didn't come back either: %s" % (says, old["name"], x)
                    with self.news:
                        self.active = old["name"] if off else None
            with self.news:
                self.trouble = says.strip() if not followed else self.trouble
        except Exception as e:                               # a bug must not leave the apps waiting forever
            with self.news:
                self.trouble = "Something went wrong while switching: %s: %s" % (type(e).__name__, e)
            raise
        finally:
            with self.news:
                job["ended"].set()
                if self.job is job:
                    self.job = None
                self.news.notify_all()
            self.refresh()

    def remember(self):
        self.c = {**self.c, "active": self.active}
        if not self.demo:
            config.save(self.path, self.c)

    def asked(self, p, path, body, job):
        url, _, key = self.engine(p)
        cut = job["cut"] if job else []
        try:
            return safe.ask(url, path, body, key, timeout=None, hold=cut)          # loading takes as long as it takes; the page shows for how long, and has a Stop button
        except Problem:
            if job and job["stop"].is_set():
                raise Stopped from None
            raise

    def load(self, p, job):
        url, kind, key = self.engine(p)
        has = lambda got: not p["model"] and got["models"] or any(same(n, p["model"]) for n in got["models"])          # noqa: E731
        try:
            got = self.models(url, kind, key)
        except safe.NotLocal:
            raise
        except Problem:
            if not p["start"]:
                raise
            got = None
        if p["start"] and not (got and has(got)):            # not running yet
            child, got = self.start(p), None
            while got is None:
                if job["stop"].wait(1):
                    raise Stopped
                try:
                    got = self.models(url, kind, key)
                except Problem:
                    if child.poll():
                        raise Problem("its start command ended with error %d%s" % (child.returncode, self.last_words(p))) from None
        if not has(got):
            raise Problem("%s doesn't have a model called %s" % (p["machine"], p["model"]) if p["model"] else "%s has no model loaded" % p["machine"])
        self.real[p["name"]] = p["model"] or got["models"][0]
        if kind == "ollama":
            self.asked(p, "/api/generate", {"model": p["model"], "keep_alive": -1}, job)          # no question: only load it, and keep it

    def clear(self, needs, new, job):
        """Ollama makes room for its own models. On a machine where somebody else needs the room, it has to be asked."""
        for m in self.c["machines"]:
            if m["name"] in needs and m["kind"] == "ollama" and m["url"] != self.engine(new)[0]:
                try:
                    loaded = self.models(m["url"], "ollama", m["key"])["loaded"]
                except safe.NoAnswer:
                    continue
                for x in loaded:
                    self.asked({"name": "", "machine": m["name"], "url": "", "kind": ""}, "/api/generate", {"model": x["name"], "keep_alive": 0}, job)

    def unload(self, p, job, other):
        self.on.discard(p["name"])
        url, kind, key = self.engine(p)
        if p["stop"]:
            r = self.run(p["stop"])
            if r:
                raise Problem("the stop command of %s failed: %s" % (p["name"], r))
        elif p["name"] in self.children:
            child = self.children.pop(p["name"])
            if child.poll() is None:
                child.terminate()
                child.wait()
        elif kind == "ollama":
            try:
                self.asked(p, "/api/generate", {"model": p["model"], "keep_alive": 0}, job)
            except safe.NoAnswer:
                pass                                         # it isn't running, so it isn't in the way either
            return
        else:
            return                                           # somebody else runs it, and nothing here can stop it
        if other and self.engine(other)[0] == url and not other["start"]:
            return                                           # one engine for both; it stays
        began = time.monotonic()
        while job or time.monotonic() - began < 60:          # its memory is free when it doesn't answer any more. Without a job nobody can press Stop, and `docker stop` ends a program after 10 seconds
            try:
                self.models(url, kind, key)
            except Problem:
                return
            if job and job["stop"].is_set():
                raise Stopped
            time.sleep(.5)

    # ---- the commands from switch.yaml ----
    def log(self, p):
        folder = self.folder / "switch"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / (re.sub(r"\W+", "-", p["name"]).strip("-") + ".log")

    def start(self, p):
        with open(os.open(self.log(p), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
            try:
                child = subprocess.Popen([os.path.expanduser(a) for a in p["start"]], stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)          # a session of its own, so the model stays on when Spark Switch ends
            except OSError as e:
                raise Problem("can't run %s (%s)" % (p["start"][0], e.strerror or e)) from None
        self.children[p["name"]] = child
        return child

    def last_words(self, p):
        lines = self.log(p).read_text(errors="replace").strip().splitlines()
        return ": " + lines[-1].strip()[:200] if lines else ""

    @staticmethod
    def run(args):
        """None when it went well, otherwise why not."""
        try:
            r = subprocess.run([os.path.expanduser(a) for a in args], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
        except OSError as e:
            return "can't run %s (%s)" % (args[0], e.strerror or e)
        return None if r.returncode == 0 else ((r.stderr or r.stdout).strip().splitlines() or ["error %d" % r.returncode])[-1][:200]

    # ---- setup ----
    def setup(self, b):
        """Machines and profiles from the page. Commands and keys never come from there: the ones in the file are kept."""
        with self.news:
            if self.job:
                raise Problem("Wait until the change to %s is done" % self.job["to"])
            old_m, old_p = {m["name"]: m for m in self.c["machines"]}, {p["name"]: p for p in self.c["profiles"]}
            machines, profiles = [], []
            for x in config.entries(b, "machines", ("name", "url", "kind", "stats", "key", "stats_key", "was"), ("name", "url")):
                was = old_m.get(x.get("was"), {})
                x = {k: v for k, v in x.items() if k != "was"}
                for k, place in (("key", "url"), ("stats_key", "stats")):          # a key goes only where it went before
                    if not x.get(k) and was.get(place) == str(x.get(place) or "").rstrip("/"):
                        x[k] = was.get(k, "")
                machines.append(x)
            for x in config.entries(b, "profiles", ("name", "machine", "model", "also", "was"), ("name", "machine")):
                was = old_p.get(x.get("was"), {})
                keep = {k: was[k] for k in ("url", "kind", "start", "stop") if was.get(k)} if was.get("machine") == x["machine"] else {}
                profiles.append({**{k: v for k, v in x.items() if k != "was"}, **keep})
            names = {x.get("was"): x["name"] for x in b.get("profiles") or [] if x.get("was")}
            c = config.check({"machines": machines, "profiles": profiles})
            active = names.get(self.active)
            c["active"] = active if active in {p["name"] for p in c["profiles"]} else None
            if not self.demo:
                config.save(self.path, c)
            self.on = {names[n] for n in self.on if n in names and names[n] in {p["name"] for p in c["profiles"]}}
            self.c, self.active, self.seen, self.real, self.trouble = c, c["active"], {}, {}, ""
            self.refresh()
            self.watch()

    def find(self, url=None):
        """What answers at an address, or on this computer at the ports the usual engines use."""
        if url:
            url, trouble = config.address(url, "The address"), None
            for kind in config.KINDS:
                try:
                    return [{"url": url, "kind": kind, "models": self.models(url, kind)["models"]}]
                except safe.NotLocal:
                    raise
                except safe.NoAnswer as e:
                    trouble = e
            raise trouble
        out = []
        if self.demo:                                        # the demo doesn't look at your real engines
            return out
        for port, kind in ((11434, "ollama"), (8000, "openai"), (8080, "openai"), (9931, "openai"), (1234, "openai")):          # Ollama, vLLM, llama.cpp (which says it will move to 9931), LM Studio
            try:
                out.append({"url": "http://localhost:%d" % port, "kind": kind, "models": self.models("http://localhost:%d" % port, kind)["models"]})
            except Problem:
                pass
        return out

    # ---- what the page shows ----
    def state(self):
        self.watched = time.monotonic()
        with self.lock:
            job = self.job
            leaving = job and job["frees"] and job["step"] not in ("waiting", "finishing")          # the old one doesn't answer any more
            on = {m["name"]: self.seen.get(m["name"]) for m in self.c["machines"]}
            profiles = []
            for p in self.c["profiles"]:
                m = on[p["machine"]]
                loaded = bool(m) and any(same(x["name"], p["model"]) for x in m["loaded"])
                here = bool(m) and m["up"] and (not p["model"] or any(same(n, p["model"]) for n in m["models"]))
                profiles.append({"name": p["name"], "machine": p["machine"], "also": p["also"], "model": p["model"], "commands": bool(p["start"]), "active": p["name"] == self.active and not leaving, "loaded": loaded, "ready": here or bool(p["start"]), "busy": self.busy.get(p["name"], 0)})
            return {"machines": [{"name": m["name"], "url": m["url"], "kind": m["kind"], "stats_url": m["stats"], "key": bool(m["key"]), "look": on[m["name"]]} for m in self.c["machines"]], "profiles": profiles, "active": self.active, "trouble": self.trouble,
                    "job": {"to": job["to"], "from": job["from"], "step": job["step"], "seconds": int(time.time() - job["since"]), "waiting": sum(self.busy.get(n, 0) for n in self.on - {job["to"]}), "stopping": job["stop"].is_set()} if job else None, "answered": self.answered}

    def names(self):
        """For /v1/models: the name that never changes, the profiles, and every model the machines have."""
        with self.lock:
            real = [n for m in self.c["machines"] for n in self.seen.get(m["name"], {}).get("models", [])]
            return list(dict.fromkeys([STABLE, *(p["name"] for p in self.c["profiles"]), *real]))

    def close(self):
        self.over.set()
        self.cancel()

