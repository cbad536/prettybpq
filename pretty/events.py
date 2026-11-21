"""Fan-out of session events to browsers (server-sent events), with a replay buffer."""
import asyncio
import itertools
import time
from collections import deque


class EventHub:
    def __init__(self, keep: int | None = 500):
        self.events: deque[dict] = deque(maxlen=keep)
        self._ids = itertools.count(1)
        self._subs: set[asyncio.Queue] = set()

    def restore(self, events: list[dict]) -> None:
        """Load saved events (oldest first); new ids carry on after the last one."""
        self.events.extend(events)
        if events:
            self._ids = itertools.count(max(e["id"] for e in events) + 1)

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
        return ev
