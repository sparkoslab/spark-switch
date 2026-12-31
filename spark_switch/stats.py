"""How busy this computer is: graphics card and memory. It only reads, with what the system already has. Sizes are in bytes, None means "it doesn't say"."""
import re
import subprocess
import sys
from pathlib import Path


def run(*args):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=5)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def number(text, times=1):
    try:
        return round(float(text) * times)
    except ValueError:                                       # nvidia-smi writes [N/A] for what a card can't say
        return None


def nvidia(text):
    out = []
    for line in text.splitlines():
        f = [x.strip() for x in line.rsplit(",", 5)]
        if len(f) == 6:
            out.append({"name": f[0], "busy": number(f[1]), "used": number(f[2], 1 << 20), "total": number(f[3], 1 << 20), "temp": number(f[4]), "watts": number(f[5])})
    return out


def apple(text):
    """Apple's own graphics, from the system's list of devices. Its memory is the computer's memory."""
    m = re.search(r'"Device Utilization %"\s*=\s*(\d+)', text)
    if not m:
        return []
    name = re.search(r'"model"\s*=\s*"([^"]+)"', text)
    return [{"name": name.group(1) if name else "Apple graphics", "busy": int(m.group(1)), "used": None, "total": None, "temp": None, "watts": None}]


def meminfo(text):
    v = {k: int(n) << 10 for k, n in re.findall(r"^(\w+):\s+(\d+) kB", text, re.M)}
    return {"used": v["MemTotal"] - v["MemAvailable"], "total": v["MemTotal"]} if {"MemTotal", "MemAvailable"} <= set(v) else None


def vm_stat(text, total):
    """Like Activity Monitor's "memory used": apps, the system's own, and what is compressed. Cached files don't count."""
    size = re.search(r"page size of (\d+)", text)
    v = {k: int(n) for k, n in re.findall(r'^"?([^":]+)"?:\s+(\d+)\.', text, re.M)}
    need = ("Anonymous pages", "Pages purgeable", "Pages wired down", "Pages occupied by compressor")
    if not size or not total or not all(k in v for k in need):
        return None
    return {"used": (v[need[0]] - v[need[1]] + v[need[2]] + v[need[3]]) * int(size.group(1)), "total": total}


def read():
    gpus = nvidia(run("nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw", "--format=csv,noheader,nounits"))
    memory = None
    if sys.platform == "darwin":
        gpus = gpus or apple(run("ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"))
        memory = vm_stat(run("vm_stat"), number(run("sysctl", "-n", "hw.memsize") or "x"))
    elif Path("/proc/meminfo").exists():
        memory = meminfo(Path("/proc/meminfo").read_text())
    return {"gpus": gpus, "memory": memory}


def tidy(d):
    """Numbers from another machine, checked before the page shows them."""
    num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1 << 60 else None          # noqa: E731
    gpus = d.get("gpus") if isinstance(d.get("gpus"), list) else []
    m = d.get("memory") if isinstance(d.get("memory"), dict) else {}
    return {"gpus": [{"name": str(g.get("name") or "")[:60], **{k: num(g.get(k)) for k in ("busy", "used", "total", "temp", "watts")}} for g in gpus if isinstance(g, dict)],
            "memory": {"used": m["used"], "total": m["total"]} if num(m.get("used")) is not None and num(m.get("total")) else None}
