from __future__ import annotations

from datetime import datetime, timezone
import json
import queue
import threading
from typing import Any, Dict, List


class EventBus:
    """Thread-safe Server-Sent Events pub/sub hub for real-time Fixed-Ops updates."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: List[queue.Queue[str]] = []

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=100)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def publish(self, event_type: str, payload: Dict[str, Any]) -> None:
        frame = json.dumps(
            {
                "event_type": event_type,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                **payload,
            }
        )
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(frame)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(frame)
                except Exception:
                    pass


event_bus = EventBus()
