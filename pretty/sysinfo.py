"""Station info for the Terminal tab's Info button (issue #7): this computer and the BPQ node.

All read-only. The computer's details come from /proc, /sys and /etc/os-release. BPQ's
version, uptime and ports come from its own web pages (Node Stats and Ports), the same pages
a browser shows; nothing is sent to the node's command line and no BPQ file is read.
"""
from __future__ import annotations

import html
import os
import platform
import re
import shutil
import socket
import sys
import time
import urllib.request
from pathlib import Path

from .config import Config

STARTED = time.time()
REPO = Path(__file__).resolve().parent.parent
ROW_RE = re.compile(r"<tr>(.*?)</tr>", re.S | re.I)
CELL_RE = re.compile(r"<t[dh][^>]*>(.*?)(?=<t[dh]|</tr>|$)", re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def duration(secs: float) -> str:
    secs = int(secs)
    d, rest = divmod(secs, 86400)
    h, m = divmod(rest // 60, 60)
    return f"{d}d {h}h {m:02d}m" if d else f"{h}h {m:02d}m"


def os_name() -> str:
    text = _read("/etc/os-release") or ""
    m = re.search(r'^PRETTY_NAME="?([^"\n]*)"?', text, re.M)
    return m.group(1) if m else platform.system()


def system_uptime() -> float | None:
    text = _read("/proc/uptime")
    try:
        return float(text.split()[0]) if text else None
    except ValueError:
        return None


def memory() -> tuple[int, int] | None:
    """(total, available) in bytes."""
    text = _read("/proc/meminfo") or ""
    vals = dict(re.findall(r"^(MemTotal|MemAvailable):\s+(\d+) kB", text, re.M))
    if len(vals) < 2:
        return None
    return int(vals["MemTotal"]) * 1024, int(vals["MemAvailable"]) * 1024


def cpu_temp() -> float | None:
    """CPU temperature in °C from the kernel's thermal zones (a Pi has one; most VMs don't)."""
    zones = sorted(Path("/sys/class/thermal").glob("thermal_zone*"))
    best = None
    for z in zones:
        t = _read(str(z / "temp"))
        kind = (_read(str(z / "type")) or "").lower()
        try:
            c = int(t) / 1000 if t else None
        except ValueError:
            c = None
        if c is None or not -40 < c < 150:
            continue
        if any(k in kind for k in ("cpu", "soc", "x86_pkg", "k10temp", "coretemp")):
            return c
        if best is None:
            best = c
    return best


def lan_ip() -> str | None:
    """The address this computer uses on the LAN. A UDP connect sends nothing; it only asks
    the kernel which address it would send from."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))          # TEST-NET-1: never actually reached
            ip = s.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None


def pretty_version() -> str:
    """The git commit pretty is running, if it was installed with git."""
    git = REPO / ".git"
    head = _read(str(git / "HEAD"))
    if not head:
        return "unknown"
    if not head.startswith("ref: "):
        return head[:7]
    ref = head[5:]
    sha = _read(str(git / ref))
    if not sha:
        for line in (_read(str(git / "packed-refs")) or "").splitlines():
            if line.endswith(" " + ref):
                sha = line.split()[0]
    return f"{sha[:7]} ({ref.rsplit('/', 1)[-1]})" if sha else "unknown"


def _cells(row: str) -> list[str]:
    return [" ".join(html.unescape(TAG_RE.sub(" ", c)).split()) for c in CELL_RE.findall(row)]


def bpq_pages(cfg: Config) -> dict:
    """Version, uptime and ports from BPQ's Node Stats and Ports pages."""
    base = f"http://{cfg.bpq_host}:{cfg.http_port}"

    def get(path):
        with urllib.request.urlopen(base + path, timeout=10) as r:
            return r.read().decode("latin-1")

    out: dict = {}
    try:
        page = get("/Node/Stats.html")
        for row in ROW_RE.findall(page.split("Node Stats", 1)[-1]):
            c = _cells(row)
            if len(c) >= 2 and c[0] == "Version":
                out["version"] = c[1]
            elif len(c) >= 2 and c[0].startswith("Uptime"):
                d, h, m = (c[1].split(":") + ["", "", ""])[:3]
                out["uptime"] = f"{int(d)}d {int(h)}h {m}m" if d.isdigit() and h.isdigit() else c[1]
            elif len(c) >= 3 and c[0].startswith("Known Nodes"):
                out["nodes"] = f"{c[1]} nodes known (max {c[2]})"
        page = get("/Node/Ports.html")
        ports = []
        for row in ROW_RE.findall(page.split("<h2 align=center>Ports</h2>", 1)[-1]):
            c = _cells(row)
            if len(c) >= 3 and c[0].isdigit():
                ports.append({"port": int(c[0]), "driver": c[1], "id": c[2], "neighbors": []})
        out["ports"] = ports
        # Neighbours from the Routes page: Port, Call, Quality, ... A '>' before the port
        # number means the link to that neighbour is up now.
        by_port = {p["port"]: p for p in ports}
        page = get("/Node/Routes.html")
        for row in ROW_RE.findall(page.split("<h2 align=center>Routes</h2>", 1)[-1]):
            c = _cells(row)
            m = re.fullmatch(r"(>?)\s*(\d+)", c[0]) if len(c) >= 3 else None
            if m and int(m.group(2)) in by_port and c[1]:
                by_port[int(m.group(2))]["neighbors"].append(
                    {"call": c[1], "quality": c[2], "linked": bool(m.group(1))})
    except (OSError, ValueError) as e:
        out["error"] = f"BPQ's web pages didn't answer ({e})"
    return out


def gather(cfg: Config) -> dict:
    mem = memory()
    disk = None
    try:
        du = shutil.disk_usage(str(Path.home()))
        disk = {"total": du.total, "free": du.free}
    except OSError:
        pass
    try:
        load = os.getloadavg()
    except OSError:
        load = None
    up = system_uptime()
    return {
        "callsign": cfg.callsign,
        "host": {
            "hostname": socket.gethostname(),
            "lan_ip": lan_ip(),
            "os": os_name(),
            "kernel": f"{platform.release()} ({platform.machine()})",
            "cpus": os.cpu_count(),
            "uptime": duration(up) if up is not None else None,
            "load": [round(x, 2) for x in load] if load else None,
            "memory": {"total": mem[0], "available": mem[1]} if mem else None,
            "disk": disk,
            "cpu_temp": cpu_temp(),
        },
        "pretty": {
            "version": pretty_version(),
            "python": platform.python_version(),
            "uptime": duration(time.time() - STARTED),
        },
        "bpq": {"host": cfg.bpq_host, "same_machine": cfg.bpq_host in ("127.0.0.1", "localhost", "::1"),
                **bpq_pages(cfg)},
    }


if __name__ == "__main__":          # python3 -m pretty.sysinfo: print it for a quick check
    import json
    from .config import load_config
    json.dump(gather(load_config()), sys.stdout, indent=1)
