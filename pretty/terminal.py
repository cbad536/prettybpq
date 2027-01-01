"""A node terminal: one telnet session to BPQ, connected and disconnected by the user.

Whatever the user types is sent as-is, sysop commands included: it's their node. pretty only
follows whether the session is at the local node prompt or connected onward, to show it.
"""
import asyncio
import logging
import re
import time

from .config import Config
from .events import EventHub
from .telnet import BPQTelnet, TelnetError

log = logging.getLogger(__name__)

PROMPT_RE = re.compile(r"^(?:(\S+):)?(\S+?)\} ?(.*)$")      # "ALIAS:CALL-2} text"
RETURNED_RE = re.compile(r"^Returned to Node (\S+)", re.I)
BANNER_RE = re.compile(r"Connected to (\S+?)'s Telnet Server", re.I)
MAX_LINE = 250
MIN_SEND_GAP = 0.3
# A line with no newline yet is shown after this many quiet seconds: a prompt, or half a line
# from a slow link. pretty keeps it, and when the rest arrives the browser replaces it with the
# whole line (issue #21: over RF a line often comes in two frames seconds apart).
PARTIAL_FLUSH = 0.6


class TerminalService:
    def __init__(self, cfg: Config, bpq_user: str, bpq_password: str):
        self.cfg = cfg
        self._user, self._password = bpq_user, bpq_password
        self.hub = EventHub(keep=300)     # like the screen (issue #12)
        self.state = "disconnected"     # disconnected | connecting | connected
        self.at_node = True             # at the local node prompt vs. connected onward
        self.where = ""                 # what we're connected onward to, for the UI
        self.nodecall = ""
        self._tn: BPQTelnet | None = None
        self._task: asyncio.Task | None = None
        self._last_send = 0.0
        self._lock = asyncio.Lock()
        self._buf = ""                  # the start of a line whose newline hasn't come yet

    def snapshot(self) -> dict:
        return {"state": self.state, "at_node": self.at_node, "where": self.where,
                "nodecall": self.nodecall}

    def _set_state(self, state: str) -> None:
        self.state = state
        self.hub.publish({"kind": "state", **self.snapshot()})

    def _set_where(self, at_node: bool, where: str = "") -> None:
        if (at_node, where) != (self.at_node, self.where):
            self.at_node, self.where = at_node, where
            self.hub.publish({"kind": "state", **self.snapshot()})

    # ---- user actions -------------------------------------------------------------------
    async def connect(self) -> None:
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._run())

    async def disconnect(self) -> None:
        tn = self._tn
        if tn and tn.writer:
            try:
                await tn.send_line("BYE")
                await asyncio.sleep(0.3)
            except Exception:
                pass
            await tn.close()
        if self._task:
            try:
                await asyncio.wait_for(asyncio.shield(self._task), 5)
            except (Exception, asyncio.CancelledError):
                self._task.cancel()

    async def send(self, text: str) -> str | None:
        text = text.replace("\r", " ").replace("\n", " ")[:MAX_LINE].rstrip()
        if self.state != "connected" or not self._tn:
            return "Not connected. Press Connect first."
        self._buf = ""                  # a prompt on screen stays as it is; the reply is new text
        self.hub.event("in", text=text)
        async with self._lock:
            gap = self._last_send + MIN_SEND_GAP - time.monotonic()
            if gap > 0:
                await asyncio.sleep(gap)
            await self._tn.send_line(text)
            self._last_send = time.monotonic()
        return None

    # ---- the session --------------------------------------------------------------------
    async def _run(self) -> None:
        self._set_where(True)
        self._set_state("connecting")
        tn = BPQTelnet(self.cfg.bpq_host, self.cfg.telnet_port, self._user, self._password)
        try:
            banner = await tn.connect()
            m = BANNER_RE.search(banner)
            self.nodecall = m.group(1).upper() if m else ""
            self._tn = tn
            self._set_state("connected")
            for line in banner.strip("\n").split("\n"):
                self.hub.event("out", text=line)
            await self._read(tn)
        except (OSError, TelnetError, asyncio.TimeoutError) as e:
            self.hub.event("note", text=f"Connection problem: {e}")
        finally:
            self._tn = None
            await tn.close()
            self.hub.event("note", text="Disconnected.")
            self.at_node, self.where = True, ""
            self._set_state("disconnected")

    async def _read(self, tn: BPQTelnet) -> None:
        self._buf = ""
        shown = False                    # self._buf is on screen as a partial line
        while True:
            try:
                wait = PARTIAL_FLUSH if self._buf and not shown else None
                data = await asyncio.wait_for(tn._recv(), wait)
            except asyncio.TimeoutError:
                self._line(self._buf, partial=True)   # kept: the rest may still come
                shown = True
                continue
            if not data:
                if self._buf:
                    self._line(self._buf)
                return
            self._buf += BPQTelnet._clean(data)
            *done, self._buf = self._buf.split("\n")
            for line in done:
                self._line(line)
            shown = False

    def _line(self, line: str, partial: bool = False) -> None:
        self._track(line)
        self.hub.event("out", text=line, partial=partial)

    def _track(self, line: str) -> None:
        """Follow whether we're at the local node prompt or connected onward."""
        m = RETURNED_RE.match(line)
        if m and self._is_local(m.group(1)):
            self._set_where(True)
            return
        m = PROMPT_RE.match(line)
        if not m:
            return
        call, rest = m.group(2), m.group(3)
        if not self._is_local(call):
            return
        c = re.match(r"Connected to (\S+)", rest, re.I)
        if c:
            self._set_where(False, c.group(1))
        else:
            self._set_where(True)

    def _is_local(self, call: str) -> bool:
        return bool(self.nodecall) and call.upper() == self.nodecall
