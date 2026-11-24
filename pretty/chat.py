"""BPQ chat over telnet: one session, joined and left only when the user asks.

Whatever the user types is sent as-is (/N name and /Q QTH included). pretty keeps no name or
QTH of its own: the stations list, including your own entry, always comes from BPQ's /U.
"""
import asyncio
import html
import logging
import re
import time
import urllib.parse
import urllib.request

from .config import Config
from .events import EventHub
from .telnet import BPQTelnet, TelnetError

log = logging.getLogger(__name__)

PRESENCE_RE = re.compile(r"^([A-Z0-9/]+(?:-\d{1,2})?)\s*: (.*?)\s*\*\*\* (.*)$")
MESSAGE_RE = re.compile(r"^([A-Z0-9/]{3,9}(?:-\d{1,2})?)(?:\s+(.*?))?\s+: (.*)$")
USERS_HDR_RE = re.compile(r"^(\d+) Station\(s\) connected:")
USER_RE = re.compile(r"^(\S+)\s+at\s+(\S+)\s+(.*?)\s*\[(.*?)\]\s*Idle for (\d+) seconds", re.I)
LEFT_CHAT_RE = re.compile(r"returned to node|\*\*\* disconnected", re.I)
# BPQ chat drops a user who hasn't sent a message for 2 hours (commands like /U don't count).
IDLE_OUT_RE = re.compile(r"\*\*\* disconnected - idle time exceeded", re.I)
# A chat node that hasn't seen this station before asks for a name first, with no line ending;
# the next line sent becomes the name. pretty answers it with the name (and QTH) from the
# station's BBS user record, so BPQ stays the one place they're kept.
NAME_PROMPT_RE = re.compile(r"enter your name", re.I)

MAX_LINE = 230           # bytes (UTF-8); chatPaclen is usually 236


def clip_utf8(text: str, limit: int) -> str:
    """The longest start of text that is at most limit bytes in UTF-8, cut between
    characters (an emoji is 4 bytes, so the line limit counts bytes, not characters)."""
    return text.encode("utf-8")[:limit].decode("utf-8", "ignore")
MIN_SEND_GAP = 0.5       # seconds between lines we send
USERS_REFRESH = 300      # seconds between automatic /U refreshes


def bbs_user_name(cfg: Config, user: str, password: str, call: str) -> tuple[str, str]:
    """Name and QTH from the station's BBS user record (BPQ's Mail admin pages).
    Returns ("", "") if they can't be read."""
    base = f"http://{cfg.bpq_host}:{cfg.http_port}"

    def get(path, data=None):
        req = urllib.request.Request(base + path, data=data)
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.read().decode("latin-1")
    try:
        key = re.search(r"M[0-9A-F]{12}", get("/Mail/Header"))      # open from BPQ's own host
        if not key:
            form = urllib.parse.urlencode({"user": user, "password": password}).encode()
            key = re.search(r"M[0-9A-F]{12}", get("/Mail/Signon?Mail", form))
        if not key:
            return "", ""
        page = get(f"/Mail/UserDetails?{key.group()}", call.encode())
    except (OSError, ValueError) as e:
        log.warning("couldn't read the BBS user record: %s", e)
        return "", ""

    def field(n):
        m = re.search(rf'name="{n}"\s+value="([^"]*)"|value="([^"]*)"\s+name="{n}"', page)
        return html.unescape((m.group(1) or m.group(2)) if m else "").strip()
    name, qth = field("Name"), field("QTH")
    return ("" if name.upper() == call.upper() else name), qth


class ChatService:
    def __init__(self, cfg: Config, bpq_user: str, bpq_password: str):
        self.cfg = cfg
        self._user, self._password = bpq_user, bpq_password
        self.mycall = (cfg.callsign or bpq_user).upper().split("-")[0]
        self.state = "left"               # left | joining | joined | reconnecting
        self.want_joined = False
        self.users: list[dict] = []
        self.hub = EventHub(path=cfg.state_dir / "chat.json")   # history survives a restart
        # Whether the user wants to be in chat, kept across restarts: pretty rejoins at start
        # if it was in chat when it stopped. Only Join/Leave in the UI change it.
        self._joined_flag = cfg.state_dir / "chat-joined"
        self._task: asyncio.Task | None = None
        self._tn: BPQTelnet | None = None
        self._last_send = 0.0
        self._send_lock = asyncio.Lock()
        self._users_block: list[dict] | None = None
        self._users_expected = 0
        self._users_soon: asyncio.TimerHandle | None = None
        self._idle_out = False            # BPQ dropped us for being idle: rejoin quietly

    # ---- events to browsers -------------------------------------------------------------
    def _event(self, kind: str, **data) -> None:
        self.hub.event(kind, **data)

    def _set_state(self, state: str, detail: str = "") -> None:
        self.state = state
        self.hub.publish({"kind": "state", "state": state, "detail": detail})

    def snapshot(self) -> dict:
        return {"state": self.state, "users": self.users, "mycall": self.mycall}

    # ---- user actions -------------------------------------------------------------------
    @property
    def was_joined(self) -> bool:
        return self._joined_flag.exists()

    def _remember(self, joined: bool) -> None:
        try:
            if joined:
                self._joined_flag.parent.mkdir(parents=True, exist_ok=True)
                self._joined_flag.touch()
            else:
                self._joined_flag.unlink(missing_ok=True)
        except OSError as e:
            log.warning("chat: can't remember joined/left (%s)", e)

    async def join(self) -> None:
        self.want_joined = True
        self._remember(True)
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def leave(self, remember: bool = True) -> None:
        """Leave chat. remember=False (pretty shutting down) keeps "rejoin at start"."""
        self.want_joined = False
        if remember:
            self._remember(False)
        tn = self._tn
        if tn and tn.writer:
            try:
                await tn.send_line("/B")          # leave chat cleanly, back to the node
                await asyncio.sleep(0.5)
                await tn.send_line("BYE")
            except Exception:
                pass
            await tn.close()
        if self._task and not self._task.done():
            if tn is None:
                self._task.cancel()               # waiting to reconnect; just stop
            try:
                await asyncio.wait_for(asyncio.shield(self._task), 5)
            except (Exception, asyncio.CancelledError):
                self._task.cancel()
        self.users = []
        self._set_state("left")

    async def send(self, text: str) -> str | None:
        """Send a line to chat. Returns an error message for the user, or None."""
        text = clip_utf8(" ".join(text.split()), MAX_LINE)
        if not text:
            return None
        if self.state != "joined" or not self._tn:
            return "Not in chat. Press Join first."
        word = text.split()[0].lower()
        if word in ("/b", "/quit", "/bye"):
            await self.leave()
            return None
        await self._send(text)
        if word in ("/n", "/q"):
            self._refresh_users_soon()     # show BPQ's updated name/QTH in the list
        return None

    async def _send(self, text: str) -> None:
        async with self._send_lock:
            gap = self._last_send + MIN_SEND_GAP - time.monotonic()
            if gap > 0:
                await asyncio.sleep(gap)
            await self._tn.send_line(text)
            self._last_send = time.monotonic()

    # ---- the session --------------------------------------------------------------------
    async def _run(self) -> None:
        backoff = 5
        while self.want_joined:
            self._set_state("joining")
            tn = BPQTelnet(self.cfg.bpq_host, self.cfg.telnet_port, self._user, self._password)
            self._idle_out = False
            joined_at = time.monotonic()
            try:
                await tn.connect()
                self._tn = tn
                await tn.send_line(self.cfg.chat_command)
                greeting = await tn._read_quiet(10, quiet=1.5)
                if NAME_PROMPT_RE.search(greeting):
                    await self._answer_name_prompt(tn)
                self._set_state("joined")
                for line in greeting.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
                    if not NAME_PROMPT_RE.search(line) and self._handle_line(line):
                        break
                backoff = 5
                refresher = asyncio.create_task(self._refresh_users_loop())
                try:
                    async for line in tn.lines():
                        if self._handle_line(line):
                            break
                finally:
                    refresher.cancel()
            except (OSError, TelnetError, asyncio.TimeoutError) as e:
                log.warning("chat session: %s", e)
                self._event("system", text=f"Chat connection problem: {e}")
            finally:
                self._tn = None
                await tn.close()
            if not self.want_joined:
                break
            if self._idle_out and time.monotonic() - joined_at > 600:
                # BPQ's 2-hour idle limit: expected, rejoin now (not if it came right away)
                log.info("chat: BPQ idle timeout, rejoining")
                self._event("system", text="BPQ chat drops users after 2 hours without a "
                            "message; rejoined.")
                continue
            self._event("system", text=f"Disconnected from chat; retrying in {backoff} s.")
            self._set_state("reconnecting")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 300)
        self.users = []
        self._set_state("left")

    async def _answer_name_prompt(self, tn: BPQTelnet) -> None:
        """Chat asked for a name (first join on this chat node): answer with the BBS's."""
        name, qth = await asyncio.to_thread(bbs_user_name, self.cfg, self._user, self._password,
                                            self.mycall)
        await tn.send_line(name or self.mycall)
        await asyncio.sleep(MIN_SEND_GAP)
        if qth:
            await tn.send_line(f"/Q {qth}")
        self._event("system", text=f"First time on this chat node: your name was set to "
                    f"{name or self.mycall}" + (f" and QTH to {qth}" if qth else "") +
                    " from your BBS user record. Change them with /N and /Q.")

    async def _refresh_users_loop(self) -> None:
        await asyncio.sleep(2)
        while True:
            await self._send("/U")
            await asyncio.sleep(USERS_REFRESH)

    def _refresh_users_soon(self) -> None:
        if self._users_soon:
            self._users_soon.cancel()
        loop = asyncio.get_running_loop()
        self._users_soon = loop.call_later(
            3, lambda: self._tn and asyncio.create_task(self._send("/U")))

    def _handle_line(self, line: str) -> bool:
        """Parse one line from the chat server. Returns True if we've left chat."""
        # Some chat clients send HTML-escaped text: don&#x27;t -> don't.
        line = html.unescape(line).rstrip()
        if self._users_block is not None:               # inside a /U listing
            m = USER_RE.match(line.strip())
            if m:
                call, node, nameqth, topic, idle = m.groups()
                name, _, qth = nameqth.partition(", ")
                self._users_block.append({"call": call, "node": node, "name": name,
                                          "qth": qth, "topic": topic, "idle": int(idle)})
            if len(self._users_block) >= self._users_expected or not m:
                self.users = self._users_block
                self._users_block = None
                self.hub.publish({"kind": "users", "users": self.users})
            if m:
                return False
        if not line.strip() or line.strip() == "Chat Keepalive":
            return False
        m = USERS_HDR_RE.match(line)
        if m:
            self._users_block, self._users_expected = [], int(m.group(1))
            return False
        m = PRESENCE_RE.match(line)
        if m:
            call, name, what = m.groups()
            self._event("presence", call=call, name=name, text=what)
            if call.split("-")[0] != self.mycall:     # our own join is covered by the first /U
                self._refresh_users_soon()
            return False
        m = MESSAGE_RE.match(line)
        if m:
            call, name, text = m.groups()
            self._event("message", call=call, name=name or "", text=text,
                        own=call.split("-")[0] == self.mycall)
            return False
        if IDLE_OUT_RE.search(line):
            self._idle_out = True
            return True
        if LEFT_CHAT_RE.search(line):
            self._event("system", text=line)
            return True
        self._event("system", text=line)
        return False
