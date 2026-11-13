"""BPQ chat over telnet: one session, joined and left only when the user asks.

Uses only ordinary chat commands. Commands that would change what BPQ stores about the user
(/N name, /Q QTH) are refused here, because pretty's chat window never changes BPQ settings.
"""
import asyncio
import itertools
import logging
import re
import time
from collections import deque

from .config import Config
from .telnet import BPQTelnet, TelnetError

log = logging.getLogger(__name__)

PRESENCE_RE = re.compile(r"^([A-Z0-9/]+(?:-\d{1,2})?)\s*: (.*?)\s*\*\*\* (.*)$")
MESSAGE_RE = re.compile(r"^([A-Z0-9/]{3,9}(?:-\d{1,2})?)(?:\s+(.*?))?\s+: (.*)$")
USERS_HDR_RE = re.compile(r"^(\d+) Station\(s\) connected:")
USER_RE = re.compile(r"^(\S+)\s+at\s+(\S+)\s+(.*?)\s*\[(.*?)\]\s*Idle for (\d+) seconds", re.I)
LEFT_CHAT_RE = re.compile(r"returned to node|\*\*\* disconnected", re.I)

BLOCKED = {
    "/n": "/N sets your stored chat name, which changes BPQ's saved data, so pretty won't send it.",
    "/q": "/Q sets your stored chat QTH, which changes BPQ's saved data, so pretty won't send it.",
}
MAX_LINE = 230           # chatPaclen is usually 236
MIN_SEND_GAP = 0.5       # seconds between lines we send
USERS_REFRESH = 300      # seconds between automatic /U refreshes


class ChatService:
    def __init__(self, cfg: Config, bpq_user: str, bpq_password: str):
        self.cfg = cfg
        self._user, self._password = bpq_user, bpq_password
        self.mycall = (cfg.callsign or bpq_user).upper().split("-")[0]
        self.state = "left"               # left | joining | joined | reconnecting
        self.want_joined = False
        self.users: list[dict] = []
        self.events: deque[dict] = deque(maxlen=500)
        self._ids = itertools.count(1)
        self._subs: set[asyncio.Queue] = set()
        self._task: asyncio.Task | None = None
        self._tn: BPQTelnet | None = None
        self._last_send = 0.0
        self._send_lock = asyncio.Lock()
        self._users_block: list[dict] | None = None
        self._users_expected = 0
        self._users_soon: asyncio.TimerHandle | None = None

    # ---- events to browsers -------------------------------------------------------------
    def subscribe(self) -> asyncio.Queue:
        q = asyncio.Queue(maxsize=1000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def _publish(self, event: dict) -> None:
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                self._subs.discard(q)     # a stuck browser; it will reconnect

    def _event(self, kind: str, **data) -> None:
        ev = {"id": next(self._ids), "t": time.time(), "kind": kind, **data}
        self.events.append(ev)
        self._publish(ev)

    def _set_state(self, state: str, detail: str = "") -> None:
        self.state = state
        self._publish({"kind": "state", "state": state, "detail": detail})

    def snapshot(self) -> dict:
        return {"state": self.state, "users": self.users, "mycall": self.mycall}

    # ---- user actions -------------------------------------------------------------------
    async def join(self) -> None:
        self.want_joined = True
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def leave(self) -> None:
        self.want_joined = False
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
        text = " ".join(text.split())[:MAX_LINE]
        if not text:
            return None
        if self.state != "joined" or not self._tn:
            return "Not in chat. Press Join first."
        word = text.split()[0].lower()
        if word in BLOCKED:
            return BLOCKED[word]
        if word in ("/b", "/quit", "/bye"):
            await self.leave()
            return None
        await self._send(text)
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
            try:
                await tn.connect()
                self._tn = tn
                await tn.send_line(self.cfg.chat_command)
                self._set_state("joined")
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
            self._event("system", text=f"Disconnected from chat; retrying in {backoff} s.")
            self._set_state("reconnecting")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 300)
        self.users = []
        self._set_state("left")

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
        line = line.rstrip()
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
                self._publish({"kind": "users", "users": self.users})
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
        if LEFT_CHAT_RE.search(line):
            self._event("system", text=line)
            return True
        self._event("system", text=line)
        return False
