"""Fan-out of session events to browsers (server-sent events), with a replay buffer.

With a path, the replay buffer is also saved there (pretty's own state folder, never a BPQ
file), at most every SAVE_DELAY seconds and on save(), and loaded back at start, so the
history survives a restart.
"""
import asyncio
import itertools
import json
import logging
import os
import time
from collections import deque
from pathlib import Path

log = logging.getLogger(__name__)
SAVE_DELAY = 10


class EventHub:
    def __init__(self, keep: int | None = 500, path: Path | None = None):
        self.events: deque[dict] = deque(maxlen=keep)
        self._ids = itertools.count(1)
        self._subs: set[asyncio.Queue] = set()
        self.path = path
        self._save_handle: asyncio.TimerHandle | None = None
        if path:
            self._load()

    def _load(self) -> None:
        try:
            events = json.loads(self.path.read_text())
            events = [e for e in events if isinstance(e, dict) and isinstance(e.get("id"), int)]
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            log.warning("history %s not loaded (%s)", self.path.name, e)
            return
        self.events.extend(events)
        if events:                        # new ids carry on after the saved ones
            self._ids = itertools.count(max(e["id"] for e in events) + 1)

    def save(self) -> None:
        """Write the replay buffer to path now (small; atomic replace)."""
        if self._save_handle:
            self._save_handle.cancel()
            self._save_handle = None
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(list(self.events)))
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("history %s not saved (%s)", self.path.name, e)

    @property
    def last_id(self) -> int:
        return self.events[-1]["id"] if self.events else 0

    def subscribe(self) -> asyncio.Queue:
        q = asyncio.Queue(maxsize=2000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def publish(self, event: dict) -> None:
        """Send to everyone now, without keeping it for replay (state changes, lists)."""
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                self._subs.discard(q)     # a stuck browser; it will reconnect

    def event(self, kind: str, **data) -> dict:
        """Send and keep for replay to browsers that connect later."""
        ev = {"id": next(self._ids), "t": time.time(), "kind": kind, **data}
        self.events.append(ev)
        self.publish(ev)
        if self.path and not self._save_handle:
            self._save_handle = asyncio.get_running_loop().call_later(SAVE_DELAY, self.save)
        return ev
