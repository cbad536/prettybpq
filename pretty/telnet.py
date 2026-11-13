"""Async client for the BPQ telnet server (bpq32.cfg TCPPORT).

Behaves like a polite human user: one connection, line-at-a-time, no option negotiation beyond
refusing everything. Never sends anything that changes BPQ configuration.
"""
import asyncio
import logging
import re

log = logging.getLogger(__name__)

IAC = 255
_IAC_RE = re.compile(rb"\xff[\xfb-\xfe].|\xff[\xf0-\xfa]|\xff\xff", re.S)
# ANSI sequences first, then ESC + one byte (BPQ chat colour codes, e.g. ESC "c" before a
# callsign), then any other control character.
_CTRL_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x1b.|[\x00-\x08\x0b-\x1f\x7f]", re.S)


class TelnetError(Exception):
    pass


class BPQTelnet:
    def __init__(self, host: str, port: int, user: str, password: str):
        self.host, self.port = host, port
        self._user, self._password = user, password
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self._buf = b""

    def __repr__(self):
        return f"<BPQTelnet {self.host}:{self.port}>"

    async def connect(self, timeout: float = 15) -> str:
        """Connect and log in. Returns the banner text after login."""
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), timeout)
        # BPQ shows its LOGINPROMPT and PASSWORDPROMPT (station-specific text), each without a
        # newline; wait for the server to go quiet, then answer.
        await self._read_quiet(timeout)
        self._send_raw(self._user)
        await self._read_quiet(timeout)
        self._send_raw(self._password)
        banner = await self._read_quiet(timeout, quiet=1.5)
        if "connected to" not in banner.lower():
            await self.close()
            raise TelnetError("BPQ telnet login failed (check the BPQ user and password)")
        return banner

    def _send_raw(self, text: str) -> None:
        self.writer.write(text.encode("utf-8", "replace") + b"\r")

    async def send_line(self, text: str) -> None:
        text = text.replace("\r", " ").replace("\n", " ")
        self._send_raw(text)
        await self.writer.drain()

    async def read_until(self, pattern: "re.Pattern", timeout: float = 15) -> str:
        """Read until the text so far matches `pattern` (e.g. a prompt). Returns all of it."""
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        text = ""
        while not pattern.search(text):
            left = end - loop.time()
            if left <= 0:
                raise TelnetError("BPQ didn't answer in time")
            data = await asyncio.wait_for(self._recv(), left)
            if not data:
                raise TelnetError("BPQ closed the telnet connection")
            text += self._clean(data)
        return text

    async def _read_quiet(self, timeout: float, quiet: float = 0.7) -> str:
        """Read until nothing new arrives for `quiet` seconds (or `timeout` overall)."""
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        chunks = []
        got_any = False
        while loop.time() < end:
            try:
                data = await asyncio.wait_for(self._recv(), quiet if got_any else end - loop.time())
            except asyncio.TimeoutError:
                break
            if not data:
                raise TelnetError("BPQ closed the telnet connection")
            got_any = True
            chunks.append(data)
        return self._clean(b"".join(chunks))

    async def _recv(self) -> bytes:
        data = await self.reader.read(4096)
        return self._handle_iac(data)

    @staticmethod
    def _handle_iac(data: bytes) -> bytes:
        # Strip telnet commands without answering them: BPQ drops the connection if we refuse
        # its WILL ECHO / WILL SGA, and it works fine when they're simply ignored.
        return _IAC_RE.sub(lambda m: b"\xff" if m.group() == b"\xff\xff" else b"", data)

    @staticmethod
    def _clean(data: bytes) -> str:
        text = data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
        return _CTRL_RE.sub("", text)

    async def lines(self):
        """Yield complete lines until the connection closes."""
        while True:
            data = await self._recv()
            if not data:
                if self._buf:
                    yield self._clean(self._buf)
                    self._buf = b""
                return
            self._buf += data.replace(b"\r\n", b"\r").replace(b"\n", b"\r")
            *done, self._buf = self._buf.split(b"\r")
            for raw in done:
                yield self._clean(raw)

    async def close(self) -> None:
        if self.writer:
            try:
                self.writer.close()
                await asyncio.wait_for(self.writer.wait_closed(), 3)
            except Exception:
                pass
            self.writer = None
