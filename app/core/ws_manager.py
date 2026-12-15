from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from fastapi import WebSocket


class ConnectionManager:
    """Gestor en memoria de conexiones WebSocket activas indexadas por usuario_id y rol."""

    def __init__(self) -> None:
        self._by_user: dict[int, set[WebSocket]] = defaultdict(set)
        self._by_role: dict[str, set[WebSocket]] = defaultdict(set)
        self._meta: dict[WebSocket, tuple[int, str]] = {}

    async def connect(self, websocket: WebSocket, usuario_id: int, rol: str) -> None:
        await websocket.accept()
        self._by_user[usuario_id].add(websocket)
        self._by_role[rol].add(websocket)
        self._meta[websocket] = (usuario_id, rol)

    def disconnect(self, websocket: WebSocket) -> None:
        meta = self._meta.pop(websocket, None)
        if not meta:
            return
        usuario_id, rol = meta
        user_sockets = self._by_user.get(usuario_id)
        if user_sockets:
            user_sockets.discard(websocket)
            if not user_sockets:
                self._by_user.pop(usuario_id, None)

        role_sockets = self._by_role.get(rol)
        if role_sockets:
            role_sockets.discard(websocket)
            if not role_sockets:
                self._by_role.pop(rol, None)

    async def _safe_send(self, websocket: WebSocket, payload: dict[str, Any]) -> None:
        try:
            await websocket.send_json(payload)
        except Exception:
            self.disconnect(websocket)

    async def send_to_user(self, usuario_id: int, payload: dict[str, Any]) -> None:
        for ws in list(self._by_user.get(usuario_id, ())):
            await self._safe_send(ws, payload)

    async def send_to_users(self, usuario_ids: Iterable[int], payload: dict[str, Any]) -> None:
        for uid in set(usuario_ids):
            await self.send_to_user(uid, payload)

    async def send_to_role(self, rol: str, payload: dict[str, Any]) -> None:
        for ws in list(self._by_role.get(rol, ())):
            await self._safe_send(ws, payload)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        for ws in list(self._meta.keys()):
            await self._safe_send(ws, payload)

    @property
    def active_connections_count(self) -> int:
        return len(self._meta)


ws_manager = ConnectionManager()
