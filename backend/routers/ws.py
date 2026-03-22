from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, Header, HTTPException
from ..auth import get_current_user, get_user_from_token
from ..ws_manager import manager
from ..models import User

router = APIRouter(tags=["websocket"])


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, token: str = ""):
    """
    Frontend подключается: ws://localhost:8000/ws?token=<jwt>
    При любом обновлении данных сервер отправляет { "type": "update", "resource": "trades"|"accounts"|"all" }
    """
    if not token:
        await websocket.close(code=1008)
        return

    user = get_user_from_token(token)
    if not user:
        await websocket.close(code=1008)
        return

    await manager.connect(user.id, websocket)
    try:
        while True:
            # Держим соединение живым, принимаем ping от клиента
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect(user.id, websocket)


@router.post("/internal/notify")
async def notify(
    payload: dict,
    x_internal_key: str = Header(...),
):
    """
    Вызывается демоном после синхронизации MT5.
    Рассылает обновление всем подключённым клиентам конкретного пользователя.
    """
    from ..config import settings
    if x_internal_key != settings.INTERNAL_KEY:
        raise HTTPException(status_code=403, detail="Forbidden")

    user_id = payload.get("user_id")
    resource = payload.get("resource", "all")

    if user_id:
        await manager.notify_user(user_id, {"type": "update", "resource": resource})
    else:
        await manager.broadcast_all({"type": "update", "resource": resource})

    return {"ok": True}
