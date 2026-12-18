"""In-process pub/sub bus with a bounded per-session history for SSE replay."""

from __future__ import annotations

import asyncio
from collections import defaultdict


class Bus:
    def __init__(self, history_size: int = 500):
        self.history_size = history_size
        self._subs: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._history: dict[str, list[dict]] = defaultdict(list)
        self._seq: dict[str, int] = defaultdict(int)

    def publish(self, sid: str, event: dict) -> dict:
        """Assign a monotonic seq, store in history, fan out to subscribers."""
        self._seq[sid] += 1
        full = {"seq": self._seq[sid], **event}
        hist = self._history[sid]
        hist.append(full)
        if len(hist) > self.history_size:
            del hist[: len(hist) - self.history_size]
        for q in list(self._subs.get(sid, ())):
            try:
                q.put_nowait(full)
            except asyncio.QueueFull:
                # Real-time view may drop frames; the authoritative log is audit.
                pass
        return full

    def subscribe(self, sid: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._subs[sid].add(q)
        return q

    def unsubscribe(self, sid: str, q: asyncio.Queue) -> None:
        self._subs[sid].discard(q)

    def history(self, sid: str, after_seq: int = 0) -> list[dict]:
        return [ev for ev in self._history.get(sid, []) if ev.get("seq", 0) > after_seq]

    def last_seq(self, sid: str) -> int:
        return self._seq.get(sid, 0)
