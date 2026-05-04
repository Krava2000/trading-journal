from fastapi import WebSocket
import asyncio
import logging

logger = logging.getLogger(__name__)

# Главный event loop приложения. Устанавливается из main.py lifespan и
# используется sync-кодом (Stripe webhook, admin endpoints) для
# планирования notify_user через asyncio.run_coroutine_threadsafe.
_main_loop: asyncio.AbstractEventLoop | None = None


def set_main_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _main_loop
    _main_loop = loop


def notify_user_sync(user_id: int, payload: dict) -> None:
    """Безопасный вызов manager.notify_user из синхронного контекста.
    Если loop не сохранён — тихо пропускает (например при тестах)."""
    if _main_loop is None:
        return
    try:
        asyncio.run_coroutine_threadsafe(manager.notify_user(user_id, payload), _main_loop)
    except Exception as e:
        logger.debug("notify_user_sync(%s) failed: %s", user_id, e)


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

    def active_count(self) -> int:
        """Sum of active sockets across all user_ids. No lock needed —
        single-threaded asyncio: connect/disconnect are coroutines and
        the comprehension here has no await, so nothing can interleave.
        Sync method, callable from /health/detailed without going async."""
        return sum(len(conns) for conns in self._connections.values())


manager = ConnectionManager()
