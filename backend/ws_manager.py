from fastapi import WebSocket
import asyncio


class ConnectionManager:
    def __init__(self):
        # user_id → list of websockets
        self._connections: dict[int, list[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, user_id: int, ws: WebSocket):
        await ws.accept()
        async with self._lock:
            self._connections.setdefault(user_id, []).append(ws)

    async def disconnect(self, user_id: int, ws: WebSocket):
        async with self._lock:
            conns = self._connections.get(user_id, [])
            if ws in conns:
                conns.remove(ws)

    async def notify_user(self, user_id: int, payload: dict):
        async with self._lock:
            conns = list(self._connections.get(user_id, []))
        dead = []
        for ws in conns:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    conns = self._connections.get(user_id, [])
                    if ws in conns:
                        conns.remove(ws)

    async def broadcast_all(self, payload: dict):
        async with self._lock:
            user_ids = list(self._connections)
        for user_id in user_ids:
            await self.notify_user(user_id, payload)


manager = ConnectionManager()
