from datetime import datetime

from pydantic import BaseModel, ConfigDict


class NotificacionResponse(BaseModel):
    id: int
    usuario_id: int
    event: str
    titulo: str
    mensaje: str | None
    ruta: str
    leida: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class NotificacionesBandejaResponse(BaseModel):
    unread_count: int
    items: list[NotificacionResponse]
