"""The radio monitor: every frame BPQ sends or hears on its radio ports, as BPQ decodes it.

BPQ offers this to BPQTermTCP clients on its FBB port (bpq32.cfg FBBPORT): after the login the
client sends "BPQTermTCP", then a monitor-control line, and BPQ then sends each frame as
  FF 1B <'[' for TX, 0x11 for RX> <decoded text, lines split by CR> FE
and, on request, its port list as  FF FF <n>|<port> <description>|...
Read-only: pretty sends nothing else on this session, so it never changes anything in BPQ.

The monitor runs whenever pretty runs, with or without a browser open. The last KEEP_LINES lines
(as shown on screen: a frame's header and its info lines each count) are kept, sent to every
browser that opens the page, and saved in pretty's state folder so they survive a restart.
"""
import asyncio
import json
import logging
import os
import re

from .config import Config
from .events import EventHub

log = logging.getLogger(__name__)

# Monitor control: port mask (hex, bit 0 = port 1; all radio ports, not the mail monitor),
# MTX (1 = transmitted frames too, 0x80 = local time stamps), MCOM (supervisory frames),
# NODES broadcasts, colour, UI only, UTF-8, send the port list.
MONITOR_CONTROL = b"\\\\\\\\7fffffffffffffff 81 1 1 0 0 1 1\r"
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
HEADER_RE = re.compile(r"^(\d\d:\d\d:\d\d)([TR]) (.*)$")
MAX_BUF = 64 * 1024
KEEP_LINES = 300
SAVE_DELAY = 10            # seconds: the history file is written at most this often


class MonitorError(Exception):
    pass


class MonitorService:
    def __init__(self, cfg: Config, bpq_user: str, bpq_password: str):
        self.cfg = cfg
        self._user, self._password = bpq_user, bpq_password
        self.hub = EventHub(keep=None)    # trimmed here by screen lines, see _trim
        self.history_path = cfg.state_dir / "monitor.json"
        self._lines = 0
        self._save_handle: asyncio.TimerHandle | None = None
        self._load()
        self.state = "stopped"          # stopped | starting | running | reconnecting
        self.ports: list[dict] = []
        self.want_on = False
        self._task: asyncio.Task | None = None
        self._writer: asyncio.StreamWriter | None = None

    def snapshot(self) -> dict:
        return {"state": self.state, "ports": self.ports}

    def _set_state(self, state: str) -> None:
        self.state = state
        self.hub.publish({"kind": "state", **self.snapshot()})

    # ---- history ------------------------------------------------------------------------
    @staticmethod
    def _count(ev: dict) -> int:
        return 1 + len(ev.get("info") or []) if ev.get("kind") == "frame" else 1

    def _event(self, kind: str, **data) -> None:
        self.hub.event(kind, **data)
        self._trim()
        if not self._save_handle:
            self._save_handle = asyncio.get_running_loop().call_later(SAVE_DELAY, self.save)

    def _trim(self) -> None:
        events = self.hub.events
        self._lines = sum(map(self._count, events))
        while len(events) > 1 and self._lines > KEEP_LINES:
            self._lines -= self._count(events.popleft())

    def _load(self) -> None:
        try:
            events = json.loads(self.history_path.read_text())
            events = [e for e in events if isinstance(e, dict) and isinstance(e.get("id"), int)]
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            log.warning("monitor: history not loaded (%s)", e)
            return
        self.hub.restore(events)
        self._trim()

    def save(self) -> None:
        """Write the kept lines to the state folder (small; atomic replace)."""
        if self._save_handle:
            self._save_handle.cancel()
            self._save_handle = None
        try:
            self.history_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.history_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(list(self.hub.events)))
            os.replace(tmp, self.history_path)
        except OSError as e:
            log.warning("monitor: history not saved (%s)", e)

    # ---- user actions -------------------------------------------------------------------
    async def start(self) -> None:
        self.want_on = True
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self.want_on = False
        w = self._writer
        if w:
            try:
                w.write(b"BYE\r")
                await asyncio.wait_for(w.drain(), 2)
            except Exception:
                pass
            w.close()
        if self._task and not self._task.done():
            try:
                await asyncio.wait_for(asyncio.shield(self._task), 5)
            except (Exception, asyncio.CancelledError):
                self._task.cancel()
        self._set_state("stopped")

    # ---- the session --------------------------------------------------------------------
    async def _run(self) -> None:
        backoff = 5
        while self.want_on:
            self._set_state("starting")
            try:
                reader, self._writer = await self._login()
                self._set_state("running")
                self._event("note", text="Monitoring all radio ports.")
                backoff = 5
                await self._read(reader)
            except (OSError, MonitorError, asyncio.TimeoutError) as e:
                log.warning("monitor: %s", e)
                self._event("note", text=f"Monitor connection problem: {e}")
            finally:
                if self._writer:
                    self._writer.close()
                self._writer = None
            if not self.want_on:
                break
            self._event("note", text=f"Monitor stopped by BPQ; retrying in {backoff} s.")
            self._set_state("reconnecting")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 300)
        self._set_state("stopped")

    async def _login(self):
        port = self.cfg.fbb_port
        if not port:
            raise MonitorError("no FBB port set (bpq32.cfg FBBPORT); the monitor needs it")
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.cfg.bpq_host, port), 15)
        except OSError as e:
            raise MonitorError(f"can't reach BPQ's FBB port {port} ({e.strerror or e})")
        # The FBB port has no prompts: user, password, then BPQTermTCP to get monitor mode.
        writer.write(self._user.encode() + b"\r")
        writer.write(self._password.encode() + b"\rBPQTermTCP\r")
        await writer.drain()
        got = b""
        loop = asyncio.get_running_loop()
        end = loop.time() + 15
        while b"Connected to TelnetServer" not in got:
            left = end - loop.time()
            data = await asyncio.wait_for(reader.read(4096), left) if left > 0 else b""
            if not data:
                writer.close()
                raise MonitorError("BPQ FBB port login failed (check the BPQ user and password)")
            got += data
        writer.write(MONITOR_CONTROL)
        await writer.drain()
        return reader, writer

    async def _read(self, reader: asyncio.StreamReader) -> None:
        buf = b""
        while True:
            data = await reader.read(4096)
            if not data:
                return
            buf = self._parse(buf + data)
            if len(buf) > MAX_BUF:                  # never let a stray byte stall it forever
                buf = b""

    def _parse(self, buf: bytes) -> bytes:
        """Handle everything complete in buf; return the unfinished rest."""
        while buf:
            i = buf.find(b"\xff")
            if i:                                   # node text, not monitor data: skip it
                buf = b"" if i < 0 else buf[i:]
                continue
            if len(buf) < 3:
                return buf
            kind = buf[1]
            if kind == 0x1B:                        # a frame, up to FE
                end = buf.find(b"\xfe", 3)
                if end < 0:
                    return buf
                self._frame(buf[2], buf[3:end])
                buf = buf[end + 1:]
            elif kind == 0xFF:                      # port list: n|p desc|... (n entries)
                head, sep, _ = buf[2:].partition(b"|")
                if not sep:
                    return buf
                try:
                    n = int(head)
                except ValueError:
                    buf = buf[2:]
                    continue
                parts = buf[2:].split(b"|")
                if len(parts) < n + 2:
                    return buf
                self._ports([p.decode("utf-8", "replace") for p in parts[1:n + 1]])
                buf = b"|".join(parts[n + 1:])
            elif 0xFB <= kind <= 0xFE:              # telnet option negotiation: ignore
                buf = buf[3:]
            else:
                buf = buf[2:]
        return buf

    def _frame(self, colour: int, raw: bytes) -> None:
        text = raw.decode("utf-8", "replace").replace("\r\n", "\r").replace("\n", "\r")
        lines = [_CTRL_RE.sub("", l).rstrip() for l in text.split("\r")]
        lines = [l for l in lines if l] or [""]
        m = HEADER_RE.match(lines[0])
        if m:
            time, tr, head = m.groups()
        else:
            time, tr, head = "", "T" if colour == 0x5B else "R", lines[0]
        self._event("frame", time=time, dir=tr, head=head, info=lines[1:])

    def _ports(self, entries: list[str]) -> None:
        ports = []
        for e in entries:
            num, _, desc = e.partition(" ")
            if num.isdigit() and int(num) > 0:      # 0 is the mail monitor, not a radio port
                ports.append({"num": int(num), "desc": desc.strip()})
        self.ports = ports
        self.hub.publish({"kind": "state", **self.snapshot()})
