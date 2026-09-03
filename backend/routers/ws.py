from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from ..auth import get_user_from_token, COOKIE_NAME
from ..ws_manager import manager

router = APIRouter(tags=["websocket"])


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, token: str = ""):
    """
    Auth priority:
    1. httpOnly cookie (access_token)
    2. Query param ?token=... (legacy/fallback)
    """
    # Try cookie first
    jwt_token = websocket.cookies.get(COOKIE_NAME)
    # Fallback to query param
    if not jwt_token and token:
        jwt_token = token

    if not jwt_token:
        await websocket.close(code=1008)
        return

    # get_user_from_token does a blocking DB query; keep it off the event loop.
    user = await run_in_threadpool(get_user_from_token, jwt_token)
    if not user:
        await websocket.close(code=1008)
        return

    await manager.connect(user.id, websocket)
    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        await manager.disconnect(user.id, websocket)
