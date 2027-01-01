"""BPQ chat over telnet: one session, joined and left only when the user asks.

Whatever the user types is sent as-is (/N name and /Q QTH included). pretty keeps no name or
QTH of its own: the stations list, including your own entry, always comes from BPQ's /U.
"""
import asyncio
import html
import json
import logging
import os
import re
import time
import urllib.parse
import urllib.request

from .config import Config
from .events import EventHub
from .telnet import BPQTelnet, TelnetError

log = logging.getLogger(__name__)

# A join or leave: "CALL : Name *** Joined Chat". BPQ keeps a name to one word, so a line with
# spaces before *** is a message that happens to contain *** (someone pasting BPQ output).
PRESENCE_RE = re.compile(r"^([A-Z0-9/]+(?:-\d{1,2})?)\s*: ([^\s*]*)\s*\*\*\* (.*)$")
MESSAGE_RE = re.compile(r"^([A-Z0-9/]{3,9}(?:-\d{1,2})?)(?:\s+(.*?))?\s+: (.*)$")
# A message sent to this station alone with /S CALL text arrives as "K1ABC  > text" (issue #24).
DIRECT_RE = re.compile(r"^([A-Z0-9/]{3,9}(?:-\d{1,2})?)\s*> (.*)$")
# With /T (time) on, BPQ starts each line with the time; pretty shows its own (issue #20).
TIME_PREFIX_RE = re.compile(r"^\[?\d{1,2}:\d{2}(?::\d{2})?\]?\s+(?=\S)")
# BPQ's welcome text and the station's own join line can come as one line.
WELCOME_JOIN_RE = re.compile(r"^(.*/help for commands\.)(\S.*)$", re.I)
USERS_HDR_RE = re.compile(r"^(\d+) Station\(s\) connected:")
USER_RE = re.compile(r"^(\S+)\s+at\s+(\S+)\s+(.*?)\s*\[(.*?)\]\s*Idle for (\d+) seconds", re.I)
LEFT_CHAT_RE = re.compile(r"returned to node|\*\*\* disconnected", re.I)
# BPQ chat drops a user who hasn't sent a message for 2 hours (commands like /U don't count).
IDLE_OUT_RE = re.compile(r"\*\*\* disconnected - idle time exceeded", re.I)
# A chat node that hasn't seen this station before asks for a name first, with no line ending;
# the next line sent becomes the name. pretty answers it with the name (and QTH) from the
# station's BBS user record, so BPQ stays the one place they're kept.
NAME_PROMPT_RE = re.compile(r"enter your name", re.I)

# Some chat clients post automatic status lines like "V2.4 > $TH:IDL11-13-2026 11:05". BPQ
# counts them as messages (its idle time restarts), so pretty works out idle times itself,
# from the messages people type (issue #11). web/app.js has the same pattern.
STATUS_PING_RE = re.compile(r"^V[\d.]+ > \$TH:")
# pretty has heard every message since it last joined, unless it was out of chat longer
# than this in between; then what it heard before doesn't tell who has spoken since.
HEARD_GAP = 15 * 60

MAX_LINE = 230           # bytes (UTF-8); chatPaclen is usually 236
# After the user types a command (/U, /T, /H, ...), lines pretty doesn't otherwise recognise are
# BPQ's reply: shown as text, not grey (issue #19). The window grows with each reply line.
REPLY_WINDOW = 4.0       # seconds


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
        self._reply_until = 0.0           # lines until then are replies to the user's command
        self._show_users = False          # the user typed /U: show its reply too
        # When each station last sent a real message (not an automatic status line), and
        # since when pretty has been in chat without a long break, so it knows whether a
        # station has been quiet since then. Kept in the state folder.
        self._heard_path = cfg.state_dir / "chat-heard.json"
        self.said: dict[str, float] = {}
        self.heard_since: float | None = None
        self._heard_last: float | None = None     # last time pretty was in chat
        self._load_heard()

    # ---- who said something when --------------------------------------------------------
    def _load_heard(self) -> None:
        try:
            saved = json.loads(self._heard_path.read_text())
            self.said = {str(k): float(v) for k, v in saved.get("said", {}).items()}
            self.heard_since = saved.get("since")
            self._heard_last = saved.get("last")
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError, TypeError) as e:
            log.warning("chat: %s not loaded (%s)", self._heard_path.name, e)
        for ev in self.hub.events:                # the history may know some already
            if ev.get("kind") == "message" and not STATUS_PING_RE.match(ev.get("text", "")):
                self.said[ev["call"]] = max(self.said.get(ev["call"], 0), ev["t"])

    def _save_heard(self) -> None:
        try:
            self._heard_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._heard_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"said": self.said, "since": self.heard_since,
                                       "last": self._heard_last}))
            os.replace(tmp, self._heard_path)
        except OSError as e:
            log.warning("chat: %s not saved (%s)", self._heard_path.name, e)

    def save(self) -> None:
        """Save the chat history and who-said-what-when (pretty stopping)."""
        if self.state == "joined":
            self._heard_last = time.time()
        self.hub.save()
        self._save_heard()

    def _users_event(self) -> dict:
        for u in self.users:
            u["said"] = self.said.get(u["call"])
        return {"users": self.users, "heard_since": self.heard_since, "now": time.time()}

    # ---- events to browsers -------------------------------------------------------------
    def _event(self, kind: str, **data) -> None:
        self.hub.event(kind, **data)

    def _set_state(self, state: str, detail: str = "") -> None:
        self.state = state
        self.hub.publish({"kind": "state", "state": state, "detail": detail})

    def snapshot(self) -> dict:
        return {"state": self.state, "mycall": self.mycall, **self._users_event()}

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
        if word.startswith("/") and word != "/s":
            self._reply_until = time.monotonic() + REPLY_WINDOW
            self._show_users = word == "/u"
        await self._send(text)
        parts = text.split(None, 2)
        if word == "/s" and len(parts) == 3:
            # BPQ doesn't echo a direct message back, so show it here (issue #20)
            self._event("message", call=self.mycall, name="", text=parts[2], own=True,
                        direct=True, to=parts[1].upper())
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
                now = time.time()
                if (self.heard_since is None or self._heard_last is None
                        or now - self._heard_last > HEARD_GAP):
                    self.heard_since = now        # out of chat too long: start counting again
                self._heard_last = now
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
                if self.state == "joined":
                    self._heard_last = time.time()
                    self._save_heard()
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
            self._heard_last = time.time()
            self._save_heard()
            await asyncio.sleep(USERS_REFRESH)

    def _refresh_users_soon(self) -> None:
        if self._users_soon:
            self._users_soon.cancel()
        loop = asyncio.get_running_loop()
        self._users_soon = loop.call_later(
            3, lambda: self._tn and asyncio.create_task(self._send("/U")))

    def _reply(self, line: str) -> None:
        self._reply_until = max(self._reply_until, time.monotonic() + 2)
        self._event("reply", text=line)

    def _handle_line(self, line: str) -> bool:
        """Parse one line from the chat server. Returns True if we've left chat."""
        # Some chat clients send HTML-escaped text: don&#x27;t -> don't.
        line = html.unescape(line).rstrip()
        if self._users_block is not None:               # inside a /U listing
            m = USER_RE.match(TIME_PREFIX_RE.sub("", line.strip(), 1))
            if m:
                if self._show_users:
                    self._reply(line)
                call, node, nameqth, topic, idle = m.groups()
                name, _, qth = nameqth.partition(", ")
                self._users_block.append({"call": call, "node": node, "name": name,
                                          "qth": qth, "topic": topic, "idle": int(idle)})
            if len(self._users_block) >= self._users_expected or not m:
                self.users = self._users_block
                self._users_block = None
                self._show_users = False
                self.hub.publish({"kind": "users", **self._users_event()})
            if m:
                return False
        if not line.strip() or line.strip() == "Chat Keepalive":
            return False
        m = WELCOME_JOIN_RE.match(line)
        if m:
            return self._handle_line(m.group(1)) or self._handle_line(m.group(2))
        return self._handle_chat_line(line) or False

    def _handle_chat_line(self, line: str, retry: bool = True) -> bool | None:
        """A line outside a /U listing. Returns True if we've left chat."""
        m = USERS_HDR_RE.match(line)
        if m:
            self._users_block, self._users_expected = [], int(m.group(1))
            if self._show_users:
                self._reply(line)
            return False
        m = PRESENCE_RE.match(line)
        if m:
            call, name, what = m.groups()
            self._event("presence", call=call, name=name, text=what)
            if call.split("-")[0] != self.mycall:     # our own join is covered by the first /U
                self._refresh_users_soon()
            return False
        m = DIRECT_RE.match(line)
        if m:
            call, text = m.groups()
            self.said[call] = time.time()
            self._save_heard()
            self._event("message", call=call, name="", text=text,
                        own=call.split("-")[0] == self.mycall, direct=True)
            return False
        m = MESSAGE_RE.match(line)
        if m:
            call, name, text = m.groups()
            if not STATUS_PING_RE.match(text):
                self.said[call] = time.time()
                self._save_heard()
            self._event("message", call=call, name=name or "", text=text,
                        own=call.split("-")[0] == self.mycall)
            return False
        if retry and TIME_PREFIX_RE.match(line):
            return self._handle_chat_line(TIME_PREFIX_RE.sub("", line, 1), retry=False)
        if IDLE_OUT_RE.search(line):
            self._idle_out = True
            return True
        if LEFT_CHAT_RE.search(line):
            self._event("system", text=line)
            return True
        if time.monotonic() < self._reply_until:
            self._reply(line)
            return False
        # Shown grey. Logged so chat lines pretty doesn't recognise yet can be found and
        # handled (issue #20: e.g. messages in other topics).
        log.info("chat: grey line %r", line)
        self._event("system", text=line)
        return False
