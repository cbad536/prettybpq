"""Read an existing BPQ setup so `pretty setup` can fill in the station's settings by itself.

Read-only: this module never writes, moves or locks any BPQ file. It reads bpq32.cfg (and, if
present, chatconfig.cfg and linmail.cfg next to it, for the chat and BBS application numbers).
"""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

# Where linbpq usually lives, checked after the running linbpq's own directory.
COMMON_DIRS = ["~/bpq", "~/linbpq", "~/BPQ", "/opt/linbpq", "/opt/bpq", "/home/pi/bpq",
               "/home/pi/linbpq", "/usr/local/bpq"]


@dataclass
class BPQInfo:
    path: Path
    nodecall: str = ""                       # e.g. "N0CALL-2"
    callsign: str = ""                       # NODECALL without SSID, upper case
    telnet_port: int | None = None           # TCPPORT
    fbb_port: int | None = None              # FBBPORT (first one)
    http_port: int | None = None             # HTTPPORT
    chat_command: str | None = None          # APPLICATION name of the chat application
    bbs_command: str | None = None           # APPLICATION name of the BBS application
    user: str | None = None                  # a USER= login, preferring a SYSOP one
    password: str | None = None
    user_is_sysop: bool = False
    notes: list = field(default_factory=list)


def running_linbpq_dirs():
    """Working and program directories of running linbpq processes we may look at."""
    out = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            name = Path(f"/proc/{pid}/comm").read_text().strip()
            if not name.lower().startswith("linbpq"):
                continue
            out.append(Path(os.readlink(f"/proc/{pid}/cwd")))
            out.append(Path(os.readlink(f"/proc/{pid}/exe")).parent)
        except OSError:                      # another user's process, or it just exited
            continue
    return out


def find_bpq32_cfg(hint: str | None = None) -> Path | None:
    candidates = []
    if hint:
        p = Path(hint).expanduser()
        candidates.append(p if p.name.lower() == "bpq32.cfg" else p / "bpq32.cfg")
    else:
        candidates += [d / "bpq32.cfg" for d in running_linbpq_dirs()]
        candidates += [Path(d).expanduser() / "bpq32.cfg" for d in COMMON_DIRS]
    for c in candidates:
        if c.is_file():
            return c
    return None


def config_lines(text: str):
    """bpq32.cfg lines with /* ... */ blocks and ; comments removed."""
    in_block = False
    for raw in text.splitlines():
        s = raw.strip()
        if in_block:
            if s.startswith("*/"):
                in_block = False
            continue
        if s.startswith("/*"):
            in_block = "*/" not in s[2:]
            continue
        s = s.split(";", 1)[0].strip()
        if s:
            yield s


def _int(v):
    try:
        return int(v.strip().split()[0])
    except (ValueError, IndexError):
        return None


def _appl_num(path: Path, key: str):
    """ApplNum from chatconfig.cfg / BBSApplNum from linmail.cfg (libconfig format)."""
    try:
        m = re.search(rf"^\s*{key}\s*=\s*(\d+)", path.read_text(errors="replace"), re.M | re.I)
    except OSError:
        return None
    return int(m.group(1)) if m else None


def read_bpq(path: Path) -> BPQInfo:
    info = BPQInfo(path=path)
    text = path.read_text(errors="replace")      # PermissionError is the caller's to report
    apps = {}                                    # number -> name
    users = []                                   # (user, password, is_sysop)
    for line in config_lines(text):
        key, sep, val = line.partition("=")
        k = key.strip().upper()
        if k.startswith("APPLICATION ") or k.startswith("APPLICATION\t"):
            parts = [p.strip() for p in line.split(None, 1)[1].split(",")]
            if len(parts) >= 2 and parts[0].isdigit() and parts[1]:
                apps[int(parts[0])] = parts[1].upper()
            continue
        if not sep:
            continue
        if k == "NODECALL" and not info.nodecall:
            info.nodecall = val.strip().split()[0].upper() if val.strip() else ""
        elif k == "TCPPORT" and info.telnet_port is None:
            info.telnet_port = _int(val)
        elif k == "FBBPORT" and info.fbb_port is None:
            info.fbb_port = _int(val.split(",")[0])
        elif k == "HTTPPORT" and info.http_port is None:
            info.http_port = _int(val)
        elif k == "USER":
            f = [p.strip() for p in val.split(",")]
            if len(f) >= 2 and f[0]:
                flags = ",".join(f[3:]).upper()
                users.append((f[0], f[1], "SYSOP" in flags))
    info.callsign = info.nodecall.split("-")[0]

    chat_num = _appl_num(path.parent / "chatconfig.cfg", "ApplNum")
    bbs_num = _appl_num(path.parent / "linmail.cfg", "BBSApplNum")
    info.chat_command = apps.get(chat_num) if chat_num else None
    info.bbs_command = apps.get(bbs_num) if bbs_num else None
    names = set(apps.values())
    if not info.chat_command and "CHAT" in names:
        info.chat_command = "CHAT"
    if not info.bbs_command and "BBS" in names:
        info.bbs_command = "BBS"

    if users:
        sysops = [u for u in users if u[2]]
        if not sysops:
            info.notes.append("No USER= line has SYSOP; mail admin pages may not work.")
        info.user, info.password, info.user_is_sysop = (sysops or users)[0]
    else:
        info.notes.append("No USER= lines in bpq32.cfg; you'll be asked for a BPQ login.")
    if info.telnet_port is None:
        info.notes.append("No TCPPORT in bpq32.cfg: is the Telnet port configured?")
    if info.fbb_port is None:
        info.notes.append("No FBBPORT in bpq32.cfg: pretty's Monitor tab needs it.")
    if info.http_port is None:
        info.notes.append("No HTTPPORT in bpq32.cfg: WebMail and the BBS need BPQ's web server.")
    return info
