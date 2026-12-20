"""BBS mail through BPQ's own WebMail pages (HTTPPORT, /WebMail/...).

Everything goes through the same pages a browser would use: the lists, reading a message,
BPQ's Reply form (so BPQ decides the reply address), sending, and killing. One request at a
time, so BPQ's web server never sees more than a single pretty user would cause.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import calendar
import html
import logging
import re
import secrets
import time
import urllib.parse
import urllib.request

from .config import Config
from .telnet import BPQTelnet, TelnetError

log = logging.getLogger(__name__)

VIEWS = {"all": "WMALL", "personal": "WMP", "bulls": "WMB", "nts": "WMT", "mine": "WMMine",
         "sent": "WMfromMe", "received": "WMtoMe"}
KEY_RE = re.compile(r"\bW[0-9A-F]{8}\b")
PAGE_KEY_RE = re.compile(r"/WebMail/WMLogout\?(W[0-9A-F]{8})\b")   # the session's own nav link
ROW_RE = re.compile(r"<a href=/WebMail/WM\?W[0-9A-F]{8}&(\d+)>\s*\d+</a> (.*)$")
FIELD_RE = re.compile(r"""<input[^>]*\bname='?(\w+)'?[^>]*\bvalue=(?:'([^']*)'|"([^"]*)")""")
TEXTAREA_RE = re.compile(r"<textarea[^>]*>(.*?)</textarea>", re.S)
HEADER_KEYS = ("From", "To", "Type/Status", "Date/Time", "Bid", "Title")
SIGNON_RE = re.compile(r"<input[^>]*name=['\"]?password", re.I)
END_RE = re.compile(r"\n?\[End of Message #\d+ from [^\]]*\]\s*$")


BBS_PROMPT_RE = re.compile(r"(?:^|\n)de \S+>\s*$")
QUEUE_RE = re.compile(r"^(\S+) (\d+) Msgs", re.M)


MAX_ATTACH = 100 * 1024      # BPQ WebMail can't download files over 100K; links move ~1.5 KB/min
B2_HEADER_RE = re.compile(r"^(MID|Date|Type|From|To|Cc|Subject|Mbo|Body|File): ?(.*)$")
DISPOSITION_RE = re.compile(r'filename="([^"]*)"')

MAIL_KEY_RE = re.compile(r"M[0-9A-F]{12}")
RX_RE = re.compile(r'name=RX value="(\d{1,2})-(\w{3}) (\d{2}):(\d{2})Z"')
MONTHS = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug",
                                      "Sep", "Oct", "Nov", "Dec"), 1)}


# BPQ answers a send with a pop-up either way: "Message Saved" (or "... added from WP"), or
# a refusal ("Duplicate BID", "To: Call missing!"), which goes back to the form or, for
# internet mail it doesn't allow, closes it.
ALERT_RE = re.compile(r'<script>alert\("([^"]*)"\);\s*window\.(\w+)')
MAX_TO = 255                 # BPQ WebMail's limit on the whole To field
TO_SPLIT_RE = re.compile(r"[\s,;]+")


class BBSError(Exception):
    pass


def recipients(to: str) -> str:
    """Addresses separated by commas, semicolons, spaces or any mix (issue #14), in BPQ
    WebMail's form: separated by ';' (the only separator it splits on). Repeats dropped."""
    out = []
    for a in TO_SPLIT_RE.split(to.upper()):
        if a and a not in out:
            out.append(a)
    return ";".join(out)


class WebMail:
    def __init__(self, cfg: Config, bpq_user: str, bpq_password: str):
        self.cfg = cfg
        self.base = f"http://{cfg.bpq_host}:{cfg.http_port}"
        self._user, self._password = bpq_user, bpq_password
        self._key: str | None = None
        self._lock = asyncio.Lock()
        self._fwd_lock = asyncio.Lock()
        self._mail_key: str | None = None
        self._rx: dict[int, tuple] = {}      # num -> (from, to, subject, rx time or None)

    def __repr__(self):
        return f"<WebMail {self.base}>"

    # ---- HTTP ---------------------------------------------------------------------------
    def _http(self, path: str, data: bytes | None = None, ctype: str | None = None) -> str:
        return self._http_raw(path, data, ctype)[0].decode("utf-8", "replace")

    def _http_raw(self, path: str, data: bytes | None = None,
                  ctype: str | None = None) -> tuple[bytes, dict]:
        req = urllib.request.Request(self.base + path, data=data)
        if ctype:
            req.add_header("Content-Type", ctype)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read(), dict(r.headers)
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

    def _stale(self, page: str) -> bool:
        """Whether BPQ no longer knows our session key. From another host an expired key gets
        the sign-on form back. From BPQ's own machine there's no sign-on check: BPQ quietly
        starts a new session, whose key appears in the page's links, and that session ignores
        the list view (every view lists all messages)."""
        if SIGNON_RE.search(page):
            return True
        m = PAGE_KEY_RE.search(page)
        return bool(m) and m.group(1) != self._key

    def _get(self, path: str, **kw) -> str:
        """GET/POST a WebMail page with the session key, signing on again if it has expired."""
        if kw.get("data") is not None:
            # A form post (sending mail) is never repeated, so check the key before posting.
            if not self._key or self._stale(self._http(f"/WebMail/WMB?{self._key}")):
                self._signon()
            page = self._http(path.replace("{key}", self._key), **kw)
            if self._stale(page):
                self._key = None
                raise BBSError("WebMail didn't accept the session")
            return page
        for attempt in (1, 2):
            if not self._key:
                self._signon()
            page = self._http(path.replace("{key}", self._key), **kw)
            if not self._stale(page):
                return page
            log.info("WebMail session expired: signing on again")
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
        msgs = parse_list(page)
        await self._call(self._add_rx_times, msgs)
        return msgs

    # ---- received times (Mail Mgmt's message details page, read-only) -------------------
    def _add_rx_times(self, msgs: list[dict]) -> None:
        """Give each row 'rx': when it reached this BBS (or was written here), as Unix seconds.
        WebMail's list has only the date, so the time comes from Mail Mgmt's MsgDetails page,
        once per message: it never changes, so it is kept (with From/To/Subject, in case BPQ
        renumbers). Opening the details page doesn't mark a message read or change anything."""
        for m in msgs:
            ident = (m["from"], m["to"], m["subject"])
            cached = self._rx.get(m["num"])
            if not cached or cached[:3] != ident:
                try:
                    rx = self._rx_time(m["num"])
                except BBSError as e:              # times are a nicety: show the list anyway
                    log.warning("couldn't read message times: %s", e)
                    return
                cached = self._rx[m["num"]] = (*ident, rx)
            m["rx"] = cached[3]

    def _rx_time(self, num: int) -> int | None:
        for attempt in (1, 2):
            if not self._mail_key:
                self._mail_signon()
            page = self._http(f"/Mail/MsgDetails?{self._mail_key}", str(int(num)).encode())
            if f"<h4>Message {int(num)}</h4>" in page:
                m = RX_RE.search(page)
                return rx_epoch(*m.groups()) if m else None
            self._mail_key = None                  # expired key: sign on again, once
        return None

    def _mail_signon(self) -> None:
        m = MAIL_KEY_RE.search(self._http("/Mail/Header"))    # from BPQ's own host: no login
        if not m:
            form = urllib.parse.urlencode({"user": self._user, "password": self._password})
            m = MAIL_KEY_RE.search(self._http("/Mail/Signon?Mail", form.encode(),
                                              "application/x-www-form-urlencoded"))
        if not m:
            raise BBSError("Mail Mgmt sign-on failed")
        self._mail_key = m.group()

    async def read(self, num: int) -> dict:
        page = await self._call(self._get, f"/WebMail/WM?{{key}}&{int(num)}")
        return parse_message(num, page)

    async def attachment(self, num: int, index: int) -> tuple[str, bytes]:
        """Attachment `index` (1-based) of message `num`, as (filename, content)."""
        def fetch():
            self._get(f"/WebMail/DL?{{key}}&{int(num)}")    # selects the message for download
            content, headers = self._http_raw(f"/WebMail/GetDownLoad?{self._key}&{int(index)}")
            m = DISPOSITION_RE.search(headers.get("Content-Disposition", ""))
            if not m:
                raise BBSError("BPQ didn't return that attachment (files over 100K can't be "
                               "downloaded through WebMail)")
            return m.group(1), content
        return await self._call(fetch)

    async def kill(self, num: int) -> None:
        await self._call(self._get, f"/WebMail/WMDel/{int(num)}?{{key}}")

    async def reply_form(self, num: int) -> dict:
        """BPQ's own reply defaults (To, Subj) for message `num`."""
        page = await self._call(self._get, f"/WebMail/Reply/{int(num)}?{{key}}")
        fields = {m.group(1): html.unescape(m.group(2) if m.group(2) is not None else m.group(3))
                  for m in FIELD_RE.finditer(page)}
        return {"to": fields.get("To", ""), "subject": fields.get("Subj", "")}

    async def send(self, to: str, subject: str, body: str, mtype: str = "P",
                   bid: str = "", attachments: list | None = None) -> None:
        to, subject = recipients(to), " ".join(subject.split())
        if not to or not subject:
            raise BBSError("To and Subject are both needed")
        if len(to) > MAX_TO:
            raise BBSError(f"Too many recipients: BPQ takes up to {MAX_TO} characters of "
                           "addresses per message")
        if mtype not in ("P", "B", "T"):
            raise BBSError("Type must be P, B or T")
        files = []
        for a in attachments or []:
            name = re.sub(r'[\x00-\x1f"\\/]', "_", str(a.get("name", "")))[-100:] or "file"
            try:
                content = base64.b64decode(str(a.get("data", "")), validate=True)
            except (binascii.Error, ValueError):
                raise BBSError(f"Attachment {name} didn't arrive intact") from None
            files.append(("myFile[]", name, content))
        if sum(len(c) for _, _, c in files) > MAX_ATTACH:
            raise BBSError(f"Attachments are limited to {MAX_ATTACH // 1024} KB in total")
        fields = {"To": to, "Subj": subject, "Type": mtype, "BID": bid.strip(),
                  "Msg": body.replace("\r\n", "\n").replace("\n", "\r\n"), "Send": "Send"}
        data, ctype = multipart(fields, files)

        def post():
            # Reading a message (or downloading its files) leaves that message's attachments
            # in BPQ's WebMail session, and BPQ's send adds whatever the session holds to the
            # new message (issue #13). Opening the New Message page, as a browser does before
            # writing, empties it; both steps run under the one lock, so nothing comes between.
            self._get("/WebMail/NewMsg?{key}")
            return self._get("/WebMail/EMSave?{key}", data=data, ctype=ctype)
        page = await self._call(post)
        alert = ALERT_RE.search(page)
        if alert and (alert.group(2) == "history" or "allow" in alert.group(1)):
            raise BBSError("BPQ didn't send it: " + html.unescape(alert.group(1)).strip())
        m = alert or re.search(r"<h3[^>]*>(.*?)</h3>", page, re.S)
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
def rx_epoch(day: str, mon: str, hh: str, mm: str, now: float | None = None) -> int | None:
    """BPQ's '22-Nov 00:59Z' (UTC, no year) as Unix seconds: the latest such time that isn't
    in the future (a day's grace for clock skew)."""
    if mon not in MONTHS:
        return None
    now = time.time() if now is None else now
    year = time.gmtime(now).tm_year
    for y in (year, year - 1):
        try:
            t = calendar.timegm((y, MONTHS[mon], int(day), int(hh), int(mm), 0))
        except (ValueError, OverflowError):
            continue
        if t <= now + 86400:
            return t
    return None


def parse_list(page: str) -> list[dict]:
    """Rows of the fixed-width list: '13-Nov PN  9238 N0CALL  N0CALL  N1CALL  subject'."""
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
    if text.startswith("MID: "):
        return parse_b2(num, text)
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
    return {"num": int(num), "headers": headers, "body": body, "attachments": []}


def parse_b2(num: int, text: str) -> dict:
    """A Winlink B2 message (how BPQ stores mail with attachments): header lines, a blank line,
    the body (Body: gives its length), then WebMail's own 'Attachment name' previews."""
    headers, files = {}, []
    head, _, rest = text.partition("\n\n")
    for line in head.split("\n"):
        m = B2_HEADER_RE.match(line)
        if not m:
            continue
        k, v = m.group(1), m.group(2).strip()
        if k == "File":
            size, _, name = v.partition(" ")
            files.append({"index": len(files) + 1, "name": name.strip(),
                          "size": int(size) if size.isdigit() else 0})
        else:
            headers[k] = v
    try:
        body = rest.encode("utf-8")[:int(headers.get("Body", ""))].decode("utf-8", "replace")
    except ValueError:
        body = rest
    shown = {"From": headers.get("From", ""), "To": headers.get("To", ""),
             "Date/Time": headers.get("Date", ""), "Type/Status": headers.get("Type", ""),
             "Bid": headers.get("MID", ""), "Title": headers.get("Subject", "")}
    return {"num": int(num), "headers": {k: v for k, v in shown.items() if v},
            "body": END_RE.sub("", body).rstrip(), "attachments": files}


def multipart(fields: dict, files: list) -> tuple[bytes, str]:
    """BPQ's message form: text fields, attachments as myFile[], and the header/footer file
    fields (myFile2[], myFile3[]) always present, empty."""
    boundary = "----pretty" + secrets.token_hex(12)
    out = []
    for name, value in fields.items():
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                   f"{value}\r\n".encode("utf-8"))
    parts = files or [("myFile[]", "", b"")]
    parts = parts + [("myFile2[]", "", b""), ("myFile3[]", "", b"")]
    for field, filename, content in parts:
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; '
                   f'filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'
                   .encode("utf-8") + content + b"\r\n")
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"
