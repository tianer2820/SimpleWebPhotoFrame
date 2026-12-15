"""Server-Sent Events (SSE) live sync and background folder watcher."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.storage import PhotoStorage


class SyncBroker:
    """Broadcasts state/photo updates to connected frame and portal clients."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[str]] = set()

    def notify(self, reason: str) -> None:
        """Push an update event to all active SSE subscribers."""
        payload = json.dumps({"reason": reason, "ts": time.time()})
        for queue in list(self._subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    async def subscribe(self) -> AsyncIterator[str]:
        """Yield SSE frames for a single connected client."""
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=16)
        self._subscribers.add(queue)
        try:
            yield f"event: connected\ndata: {json.dumps({'ts': time.time()})}\n\n"
            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"event: update\ndata: {payload}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            self._subscribers.discard(queue)

    async def watch_folder(
        self, storage: PhotoStorage, interval: float = 3.0
    ) -> None:
        """Poll the photo directory for external changes and notify clients."""
        last_snapshot = await asyncio.to_thread(storage.snapshot)
        while True:
            await asyncio.sleep(interval)
            current = await asyncio.to_thread(storage.snapshot)
            if current != last_snapshot:
                last_snapshot = current
                self.notify("folder_change")
