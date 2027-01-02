"""Does what a stranger does with this repo, on GitHub's own Windows, macOS and Linux machines: reads the commands out of README.md and runs
them word for word, opens the page, asks for data, presses Ctrl-C, then runs the tests the README names.

    python .github/try_readme.py demo py|python3      the README's commands; `py` is what Windows people type for python3
    python .github/try_readme.py tests"""
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

WINDOWS = os.name == "nt"
README = Path("README.md").read_text(encoding="utf-8")
WORK = Path(tempfile.mkdtemp(prefix="stranger-", dir=os.environ.get("RUNNER_TEMP")))
SHELL = ["pwsh", "-NoProfile", "-Command"] if WINDOWS else ["bash", "-c"]


sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def say(text):
    print(text, flush=True)


def fail(why, output=""):
    """Also as a note on the run's own page, so nobody has to dig through a log."""
    output = output.replace("\r\n", "\n")
    for name in {str(Path.home()), str(WORK)}:
        output = output.replace(name, "~")
    say(output)
    note = (why + "\n" + output[-6000:]).replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    say("::error title=%s with Python %d.%d::%s" % (sys.platform, *sys.version_info[:2], note))
    sys.exit(1)


def commands():
    """The first block of commands that starts with git clone."""
    lines = re.search(r"```\w*\n(git clone .*?)```", README, re.S).group(1).splitlines()
    if WINDOWS:                                                       # what the README says to type there instead
        lines = [re.sub(r".*#.*\bon Windows: ", "", line) for line in lines]
    return [c for c in (re.sub(r"\s+#.*", "", line).strip() for line in lines) if c]


def shell(command, folder, **more):
    return subprocess.run([*SHELL, command], cwd=folder, **more)


def clone():
    """git clone as written, then the very commit this run is about."""
    line, cd = commands()[:2]
    say("$ " + line)
    if shell(line, WORK).returncode:
        fail("git clone failed")
    folder = WORK / cd.split()[1]
    if os.environ.get("GITHUB_SHA"):
        subprocess.run(["git", "-c", "advice.detachedHead=false", "checkout", "-q", os.environ["GITHUB_SHA"]], cwd=folder, check=True)
    return folder


def ask(url):
    """(status, body), or (0, why) when nobody answers."""
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except OSError as e:
        return 0, str(e).encode()


def ctrl_c(p):
    if WINDOWS:             # from a helper, because the keys go to everybody in that window
        subprocess.run([sys.executable, "-c", "import ctypes, sys\nk = ctypes.windll.kernel32\nk.FreeConsole()\nk.AttachConsole(int(sys.argv[1]))\n"
                        "k.SetConsoleCtrlHandler(None, 1)\nk.GenerateConsoleCtrlEvent(0, 0)", str(p.pid)], check=False)
    else:
        os.killpg(p.pid, signal.SIGINT)


def kill(p):
    if WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
    else:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def demo(python):
    folder, line, page = clone(), re.sub(r"^(python3|py) ", python + " ", commands()[2]), os.environ.get("PAGE")
    say("$ " + line)
    if not page:                                                      # nothing that keeps running: it only has to end well
        r = shell(line, folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
        out = r.stdout.decode("utf-8", "replace")
        if r.returncode or "Traceback" in out:
            fail("`%s` ended with %d" % (line, r.returncode), out)
        say(out[-3000:])
        return
    log, began = WORK / "demo.log", time.time()
    env = {k: v for k, v in os.environ.items() if k not in ("PAGE", "DATA")}
    with open(log, "wb") as out:
        p = subprocess.Popen([*SHELL, line], cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                             **({"creationflags": subprocess.CREATE_NEW_CONSOLE} if WINDOWS else {"start_new_session": True}))
    words = lambda: log.read_bytes().decode("utf-8", "replace")
    try:
        status = 0
        while not status:
            if p.poll() is not None:
                fail("`%s` ended by itself with %d" % (line, p.returncode), words())
            if time.time() - began > 90:
                fail("%s did not answer in 90 seconds" % page, words())
            time.sleep(.5)
            status, body = ask(page)
        took = time.time() - began
        if status != 200 or b"<html" not in body.lower():
            fail("the page answered %d" % status, words() + body[:500].decode("utf-8", "replace"))
        status, data = ask(page + os.environ["DATA"])
        if status != 200 or data[:1] not in (b"{", b"["):
            fail("%s answered %d" % (os.environ["DATA"], status), words() + data[:500].decode("utf-8", "replace"))
        if took > 30:
            fail("the page took %d seconds to come up" % took, words())
        ctrl_c(p)
        try:
            p.wait(20)
        except subprocess.TimeoutExpired:
            fail("it was still running 20 seconds after Ctrl-C", words())
        if ask(page)[0]:
            fail("something still answers after Ctrl-C", words())
        if "Traceback" in words():
            fail("it printed a Python error", words())
    finally:
        kill(p)
    say(words())
    say("OK: page after %.1f s, %d bytes of page, %d bytes of %s, stopped with Ctrl-C" % (took, len(body), len(data), os.environ["DATA"]))


def tests():
    folder = clone()
    lines = os.environ.get("TESTS", "").splitlines() or [re.search(r"^python3 -m unittest[^#\n]*", README, re.M).group(0).strip()]
    for line in lines:
        line = line.replace(".venv/bin/python", r".venv\Scripts\python") if WINDOWS else line
        say("$ " + line)
        r = shell(line, folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = r.stdout.decode("utf-8", "replace")
        if r.returncode:
            fail("`%s` failed" % line, out)
        say(out[-3000:])
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
                fh.write("`%s`: %s\n\n" % (line, " ".join(out.strip().splitlines()[-3:])))


if __name__ == "__main__":
    demo(sys.argv[2]) if sys.argv[1] == "demo" else tests()
