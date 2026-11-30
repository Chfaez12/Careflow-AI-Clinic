"""In-process delivery for authenticated, clinic-scoped message WebSockets."""

import asyncio
from collections import defaultdict
from uuid import UUID

from fastapi import WebSocket


class MessageRealtimeHub:
    def __init__(self) -> None:
        self._clients: dict[tuple[UUID, UUID], set[asyncio.Queue[dict]]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, clinic_id: UUID, user_id: UUID) -> asyncio.Queue[dict]:
        queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=100)
        async with self._lock:
            self._clients[(clinic_id, user_id)].add(queue)
        return queue

    async def disconnect(self, clinic_id: UUID, user_id: UUID, queue: asyncio.Queue[dict]) -> None:
        async with self._lock:
            key = (clinic_id, user_id)
            clients = self._clients.get(key)
            if clients is not None:
                clients.discard(queue)
                if not clients:
                    self._clients.pop(key, None)

    async def publish(self, clinic_id: UUID, user_ids: list[UUID], event: dict) -> None:
        async with self._lock:
            queues = [
                queue
                for user_id in set(user_ids)
                for queue in self._clients.get((clinic_id, user_id), ())
            ]
        for queue in queues:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait({"type": "resync"})


message_realtime_hub = MessageRealtimeHub()


async def send_message_events(websocket: WebSocket, queue: asyncio.Queue[dict]) -> None:
    """Deliver minimal message data to its authenticated conversation recipient."""
    while True:
        try:
            event = await asyncio.wait_for(queue.get(), timeout=25)
        except TimeoutError:
            await websocket.send_json({"type": "ping"})
            continue
        await websocket.send_json(event)
