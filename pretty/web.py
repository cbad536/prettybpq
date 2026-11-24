"""A small asyncio HTTP server for pretty's UI: static files, a JSON API and server-sent events.

Standard library only, so other stations can run pretty with nothing but Python 3.11+.
"""
import asyncio
import hashlib
import hmac
import json
import logging
import mimetypes
import re
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from .bbs import BBSError, WebMail
from . import sysinfo
from .chat import ChatService
from .config import Config, Secrets
from .terminal import TerminalService

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
COOKIE = "pretty_session"
SESSION_TTL = 30 * 86400
MAX_BODY = 512 * 1024        # long BBS messages plus base64 attachments (100 KB of files)


# ---- UI password ------------------------------------------------------------------------
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
        return hmac.compare_digest(got.hex(), digest)
    except (ValueError, AttributeError):
        return False


class Request:
    def __init__(self, method, path, query, headers, body):
        self.method, self.path, self.query = method, path, query
        self.headers, self.body = headers, body

    def cookie(self, name):
        for part in self.headers.get("cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return None

    def json(self):
        try:
            data = json.loads(self.body or b"{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}


class Response:
    def __init__(self, status=200, body=b"", ctype="application/json", headers=None):
        self.status, self.body, self.ctype = status, body, ctype
        self.headers = headers or {}

    @classmethod
    def json(cls, data, status=200, headers=None):
        return cls(status, json.dumps(data).encode(), headers=headers)


REASONS = {200: "OK", 302: "Found", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
           404: "Not Found", 405: "Method Not Allowed", 413: "Payload Too Large",
           500: "Internal Server Error"}


class App:
    def __init__(self, cfg: Config, secrets_: Secrets, chat: ChatService,
                 term: TerminalService, bbs: WebMail, mon: "MonitorService"):
        self.cfg, self.secrets, self.chat, self.term, self.bbs = cfg, secrets_, chat, term, bbs
        self.mon = mon
        self.streams = {"/api/chat/stream": chat, "/api/term/stream": term,
                        "/api/mon/stream": mon}
        # Changes whenever the web files change, so an open page knows to reload itself.
        self.ui_version = hashlib.sha1(b"".join(
            f.read_bytes() for f in sorted(WEB_DIR.rglob("*")) if f.is_file())).hexdigest()[:12]
        self.sessions: dict[str, float] = {}
        self._login_lock = asyncio.Lock()

    # ---- plumbing -----------------------------------------------------------------------
    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            req = await asyncio.wait_for(self._read_request(reader), 30)
            if req is None:
                return
            if req.path in self.streams and req.method == "GET":
                if self._authed(req):
                    await self._stream(req, writer, self.streams[req.path])
                    return
                resp = Response.json({"error": "login required"}, 401)
            else:
                resp = await self.route(req)
        except asyncio.TimeoutError:
            return
        except _BodyTooLarge:
            resp = Response.json({"error": "too large"}, 413)
        except Exception:
            log.exception("request failed")
            resp = Response.json({"error": "server error"}, 500)
        try:
            await self._write(writer, resp)
        except ConnectionError:
            pass
        finally:
            writer.close()

    async def _read_request(self, reader):
        head = await reader.readuntil(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        method, target, _ = lines[0].split(" ", 2)
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, _, v = line.partition(":")
                headers[k.strip().lower()] = v.strip()
        length = int(headers.get("content-length", 0) or 0)
        if length > MAX_BODY:
            raise _BodyTooLarge()
        body = await reader.readexactly(length) if length else b""
        url = urlsplit(target)
        return Request(method, url.path, url.query, headers, body)

    async def _write(self, writer, resp: Response):
        head = [f"HTTP/1.1 {resp.status} {REASONS.get(resp.status, 'OK')}",
                f"Content-Type: {resp.ctype}", f"Content-Length: {len(resp.body)}",
                "Connection: close", "Cache-Control: no-store",
                "X-Content-Type-Options: nosniff", "X-Frame-Options: DENY",
                "Referrer-Policy: same-origin"]
        head += [f"{k}: {v}" for k, v in resp.headers.items()]
        writer.write(("\r\n".join(head) + "\r\n\r\n").encode() + resp.body)
        await writer.drain()

    # ---- auth ---------------------------------------------------------------------------
    def _authed(self, req: Request) -> bool:
        token = req.cookie(COOKIE)
        exp = self.sessions.get(token or "")
        return bool(exp and exp > time.time())

    async def _login(self, req: Request) -> Response:
        password = str(req.json().get("password", ""))
        stored = self.secrets.get("ui_password", "")
        async with self._login_lock:           # one attempt at a time, slowed on failure
            ok = await asyncio.to_thread(check_password, password, stored)
            if not ok:
                await asyncio.sleep(1.5)
                return Response.json({"error": "wrong password"}, 401)
        token = secrets.token_urlsafe(32)
        self.sessions[token] = time.time() + SESSION_TTL
        cookie = f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_TTL}"
        return Response.json({"ok": True}, headers={"Set-Cookie": cookie})

    # ---- routes -------------------------------------------------------------------------
    async def route(self, req: Request) -> Response:
        if req.method == "POST" and req.headers.get("x-pretty") != "1":
            return Response.json({"error": "missing X-Pretty header"}, 403)   # blocks CSRF
        if req.path == "/api/login" and req.method == "POST":
            return await self._login(req)
        if req.path == "/api/logout" and req.method == "POST":
            self.sessions.pop(req.cookie(COOKIE) or "", None)
            return Response.json({"ok": True}, headers={
                "Set-Cookie": f"{COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"})
        if req.path.startswith("/api/"):
            if not self._authed(req):
                return Response.json({"error": "login required"}, 401)
            if req.path.startswith("/api/bbs/"):
                try:
                    return await self._bbs(req)
                except BBSError as e:
                    return Response.json({"error": str(e)}, 502)
            return await self._api(req)
        if req.method != "GET":
            return Response.json({"error": "method not allowed"}, 405)
        return self._static(req.path)

    async def _api(self, req: Request) -> Response:
        if req.path == "/api/me":
            return Response.json({"callsign": self.cfg.callsign, "ui": self.ui_version})
        if req.path == "/api/chat/state":
            return Response.json(self.chat.snapshot())
        if req.path == "/api/term/state":
            return Response.json(self.term.snapshot())
        if req.path == "/api/mon/state":
            return Response.json(self.mon.snapshot())
        if req.path == "/api/info":
            return Response.json(await asyncio.to_thread(sysinfo.gather, self.cfg))
        if req.method != "POST":
            return Response.json({"error": "not found"}, 404)
        if req.path == "/api/chat/join":
            await self.chat.join()
            return Response.json({"ok": True})
        if req.path == "/api/chat/leave":
            await self.chat.leave()
            return Response.json({"ok": True})
        if req.path == "/api/chat/send":
            err = await self.chat.send(str(req.json().get("text", "")))
            return Response.json({"ok": not err, "error": err})
        if req.path == "/api/term/connect":
            await self.term.connect()
            return Response.json({"ok": True})
        if req.path == "/api/term/disconnect":
            await self.term.disconnect()
            return Response.json({"ok": True})
        if req.path == "/api/mon/start":
            await self.mon.start()
            return Response.json({"ok": True})
        if req.path == "/api/mon/stop":
            await self.mon.stop()
            return Response.json({"ok": True})
        if req.path == "/api/term/send":
            err = await self.term.send(str(req.json().get("text", "")))
            return Response.json({"ok": not err, "error": err})
        return Response.json({"error": "not found"}, 404)

    async def _bbs(self, req: Request) -> Response:
        q = {k: v[0] for k, v in parse_qs(req.query).items()}
        if req.method == "GET":
            if req.path == "/api/bbs/list":
                return Response.json({"messages": await self.bbs.list(q.get("view", "all"))})
            num = _int(q.get("n"))
            if req.path == "/api/bbs/msg" and num:
                return Response.json(await self.bbs.read(num))
            if req.path == "/api/bbs/attachment" and num and _int(q.get("i")):
                name, content = await self.bbs.attachment(num, _int(q.get("i")))
                safe = re.sub(r'[^\w.\- ]', "_", name) or "attachment"
                return Response(200, content, "application/octet-stream", headers={
                    "Content-Disposition": f'attachment; filename="{safe}"; '
                                           f"filename*=UTF-8''{quote(name)}"})
            if req.path == "/api/bbs/replyform" and num:
                return Response.json(await self.bbs.reply_form(num))
        elif req.method == "POST":
            body = req.json()
            if req.path == "/api/bbs/kill":
                nums = body.get("nums") if isinstance(body.get("nums"), list) else [body.get("num")]
                nums = [n for n in map(_int, nums) if n][:1000]
                if not nums:
                    return Response.json({"error": "no messages given"}, 400)
                for n in nums:                    # one at a time, like a person clicking Kill
                    await self.bbs.kill(n)
                return Response.json({"ok": True, "killed": len(nums)})
            if req.path == "/api/bbs/forward":
                return Response.json({"started": await self.bbs.forward_now()})
            if req.path == "/api/bbs/send":
                await self.bbs.send(str(body.get("to", "")), str(body.get("subject", "")),
                                    str(body.get("body", "")), str(body.get("type", "P")),
                                    str(body.get("bid", "")),
                                    [a for a in body.get("attachments") or [] if isinstance(a, dict)])
                return Response.json({"ok": True})
        return Response.json({"error": "not found"}, 404)

    def _static(self, path: str) -> Response:
        if path == "/":
            path = "/index.html"
        f = (WEB_DIR / path.lstrip("/")).resolve()
        if WEB_DIR not in f.parents or not f.is_file():
            return Response(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        return Response(200, f.read_bytes(), ctype)

    # ---- server-sent events -------------------------------------------------------------
    async def _stream(self, req: Request, writer, service):
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                     b"Cache-Control: no-store\r\nConnection: close\r\n\r\n")
        hub = service.hub
        q = hub.subscribe()
        try:
            last = int(req.headers.get("last-event-id") or 0)
            if last > hub.last_id:              # pretty restarted with fewer events: send all
                last = 0
            writer.write(self._sse({"kind": "state", **service.snapshot()}))
            for ev in list(hub.events):
                if ev["id"] > last:
                    writer.write(self._sse(ev))
            await writer.drain()
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), 25)
                    writer.write(self._sse(ev))
                except asyncio.TimeoutError:
                    writer.write(b": ping\n\n")
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            hub.unsubscribe(q)
            writer.close()

    @staticmethod
    def _sse(ev: dict) -> bytes:
        idline = f"id: {ev['id']}\n" if "id" in ev else ""
        return f"{idline}data: {json.dumps(ev)}\n\n".encode()


def _int(v) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return 0
    return n if n > 0 else 0


class _BodyTooLarge(Exception):
    pass
