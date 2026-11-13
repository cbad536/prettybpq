"""BBS mail through BPQ's own WebMail pages (HTTPPORT, /WebMail/...).

Everything goes through the same pages a browser would use: the lists, reading a message,
BPQ's Reply form (so BPQ decides the reply address), sending, and killing. One request at a
time, so BPQ's web server never sees more than a single pretty user would cause.
"""
from __future__ import annotations

import asyncio
import html
import logging
import re
import secrets
import urllib.parse
import urllib.request

from .config import Config
from .telnet import BPQTelnet, TelnetError

log = logging.getLogger(__name__)

VIEWS = {"all": "WMALL", "personal": "WMP", "bulls": "WMB", "nts": "WMT", "mine": "WMMine",
         "sent": "WMfromMe", "received": "WMtoMe"}
KEY_RE = re.compile(r"\bW[0-9A-F]{8}\b")
ROW_RE = re.compile(r"<a href=/WebMail/WM\?W[0-9A-F]{8}&(\d+)>\s*\d+</a> (.*)$")
FIELD_RE = re.compile(r"""<input[^>]*\bname='?(\w+)'?[^>]*\bvalue=(?:'([^']*)'|"([^"]*)")""")
TEXTAREA_RE = re.compile(r"<textarea[^>]*>(.*?)</textarea>", re.S)
HEADER_KEYS = ("From", "To", "Type/Status", "Date/Time", "Bid", "Title")
SIGNON_RE = re.compile(r"<input[^>]*name=['\"]?password", re.I)
END_RE = re.compile(r"\n?\[End of Message #\d+ from [^\]]*\]\s*$")


BBS_PROMPT_RE = re.compile(r"(?:^|\n)de \S+>\s*$")
QUEUE_RE = re.compile(r"^(\S+) (\d+) Msgs", re.M)


class BBSError(Exception):
    pass


class WebMail:
    def __init__(self, cfg: Config, bpq_user: str, bpq_password: str):
        self.cfg = cfg
        self.base = f"http://{cfg.bpq_host}:{cfg.http_port}"
        self._user, self._password = bpq_user, bpq_password
        self._key: str | None = None
        self._lock = asyncio.Lock()
        self._fwd_lock = asyncio.Lock()

    def __repr__(self):
        return f"<WebMail {self.base}>"

    # ---- HTTP ---------------------------------------------------------------------------
    def _http(self, path: str, data: bytes | None = None, ctype: str | None = None) -> str:
        req = urllib.request.Request(self.base + path, data=data)
        if ctype:
            req.add_header("Content-Type", ctype)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read().decode("utf-8", "replace")
        except OSError as e:
            raise BBSError(f"BPQ web server didn't answer: {e}") from None

    def _signon(self) -> str:
        form = urllib.parse.urlencode({"user": self._user, "password": self._password}).encode()
        page = self._http("/WebMail/Signon", form, "application/x-www-form-urlencoded")
        m = KEY_RE.search(page)
        if not m:
            raise BBSError("WebMail sign-on failed (check the BPQ user and password)")
        self._key = m.group()
        return page

    def _get(self, path: str, **kw) -> str:
        """GET/POST a WebMail page with the session key, signing on again if it has expired."""
        for attempt in (1, 2):
            if not self._key:
                self._signon()
            page = self._http(path.replace("{key}", self._key), **kw)
            # An expired key gets the sign-on form back. (BPQ skips the key check for requests
            # from its own machine, so this only triggers when BPQ is on another host.)
            if not SIGNON_RE.search(page):
                return page
            self._key = None                     # sign on again and retry once
        raise BBSError("WebMail didn't accept the session")

    async def _call(self, fn, *args):
        async with self._lock:
            return await asyncio.to_thread(fn, *args)

    # ---- operations ---------------------------------------------------------------------
    async def list(self, view: str = "all") -> list[dict]:
        if view not in VIEWS:
            raise BBSError(f"unknown view {view!r}")
        page = await self._call(self._get, f"/WebMail/{VIEWS[view]}?{{key}}")
        return parse_list(page)

    async def read(self, num: int) -> dict:
        page = await self._call(self._get, f"/WebMail/WM?{{key}}&{int(num)}")
        return parse_message(num, page)

    async def kill(self, num: int) -> None:
        await self._call(self._get, f"/WebMail/WMDel/{int(num)}?{{key}}")

    async def reply_form(self, num: int) -> dict:
        """BPQ's own reply defaults (To, Subj) for message `num`."""
        page = await self._call(self._get, f"/WebMail/Reply/{int(num)}?{{key}}")
        fields = {m.group(1): html.unescape(m.group(2) if m.group(2) is not None else m.group(3))
                  for m in FIELD_RE.finditer(page)}
        return {"to": fields.get("To", ""), "subject": fields.get("Subj", "")}

    async def send(self, to: str, subject: str, body: str, mtype: str = "P",
                   bid: str = "") -> None:
        to, subject = to.strip(), " ".join(subject.split())
        if not to or not subject:
            raise BBSError("To and Subject are both needed")
        if mtype not in ("P", "B", "T"):
            raise BBSError("Type must be P, B or T")
        fields = {"To": to, "Subj": subject, "Type": mtype, "BID": bid.strip(),
                  "Msg": body.replace("\r\n", "\n").replace("\n", "\r\n"), "Send": "Send"}
        data, ctype = multipart(fields, files=("myFile[]", "myFile2[]", "myFile3[]"))
        page = await self._call(lambda: self._get("/WebMail/EMSave?{key}", data=data,
                                                  ctype=ctype))
        m = re.search(r"<h3[^>]*>(.*?)</h3>", page, re.S)
        log.info("WebMail send to %s: %s", to, html.unescape(m.group(1)).strip() if m else "?")


    # ---- forwarding (BBS text commands over telnet) -------------------------------------
    async def forward_now(self) -> list[dict]:
        """Start a forwarding cycle now with every partner BBS that has mail queued.
        Uses the BBS's own FWD QUEUE and FWD <call> NOW; changes no settings."""
        async with self._fwd_lock:
            tn = BPQTelnet(self.cfg.bpq_host, self.cfg.telnet_port, self._user, self._password)
            try:
                await tn.connect()
                await tn.send_line(self.cfg.bbs_command)
                await tn.read_until(BBS_PROMPT_RE)
                await tn.send_line("FWD QUEUE")
                queue = [{"bbs": m.group(1), "msgs": int(m.group(2))}
                         for m in QUEUE_RE.finditer(await tn.read_until(BBS_PROMPT_RE))]
                for q in queue:
                    await tn.send_line(f"FWD {q['bbs']} NOW")
                    reply = await tn.read_until(BBS_PROMPT_RE)
                    q["reply"] = " ".join(BBS_PROMPT_RE.sub("", reply).split())
                    log.info("forward now: %s (%d msgs): %s", q["bbs"], q["msgs"], q["reply"])
                await tn.send_line("B")
                return queue
            except (OSError, TelnetError, asyncio.TimeoutError) as e:
                raise BBSError(f"Couldn't start forwarding: {e}") from None
            finally:
                await tn.close()


# ---- parsing -----------------------------------------------------------------------------
def parse_list(page: str) -> list[dict]:
    """Rows of the fixed-width list: '13-Nov PN  9238 K4VBX   K4VBX   KO4SSA  subject'."""
    out = []
    for line in page.splitlines():
        m = ROW_RE.search(line)
        if not m:
            continue
        num, rest = int(m.group(1)), html.unescape(m.group(2))
        head = re.match(r"(\S+) (\S)(\S)\s+(\d+) ", rest)
        if not head:
            continue
        cols = rest[head.end():]
        out.append({"num": num, "date": head.group(1), "type": head.group(2),
                    "status": head.group(3), "size": int(head.group(4)),
                    "to": cols[0:8].strip(), "at": cols[8:16].strip(),
                    "from": cols[16:24].strip(), "subject": cols[24:].strip()})
    return out


def parse_message(num: int, page: str) -> dict:
    m = TEXTAREA_RE.search(page)
    if not m:
        raise BBSError(f"Message {num} wasn't found")
    text = html.unescape(m.group(1)).replace("\r\n", "\n").replace("\r", "\n")
    headers, lines = {}, text.split("\n")
    i = 0
    while i < len(lines):
        k, sep, v = lines[i].partition(": ")
        if not sep or k not in HEADER_KEYS:
            break
        headers[k] = v.strip()
        i += 1
    if i < len(lines) and not lines[i].strip():
        i += 1
    body = END_RE.sub("", "\n".join(lines[i:])).rstrip()
    return {"num": int(num), "headers": headers, "body": body}


def multipart(fields: dict, files: tuple = ()) -> tuple[bytes, str]:
    boundary = "----pretty" + secrets.token_hex(12)
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                     f"{value}\r\n")
    for name in files:   # BPQ's form always has these; send them empty
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
                     f'filename=""\r\nContent-Type: application/octet-stream\r\n\r\n\r\n')
    parts.append(f"--{boundary}--\r\n")
    return "".join(parts).encode("utf-8"), f"multipart/form-data; boundary={boundary}"
