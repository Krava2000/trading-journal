from fastapi import WebSocket
import asyncio


class ConnectionManager:
    def __init__(self):
        # user_id → list of websockets
        self._connections: dict[int, list[WebSocket]] = {}

    async def connect(self, user_id: int, ws: WebSocket):
        await ws.accept()
        self._connections.setdefault(user_id, []).append(ws)

    def disconnect(self, user_id: int, ws: WebSocket):
        conns = self._connections.get(user_id, [])
        if ws in conns:
            conns.remove(ws)

    async def notify_user(self, user_id: int, payload: dict):
        dead = []
        for ws in self._connections.get(user_id, []):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(user_id, ws)

    async def broadcast_all(self, payload: dict):
        for user_id in list(self._connections):
            await self.notify_user(user_id, payload)


manager = ConnectionManager()
