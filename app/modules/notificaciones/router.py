from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.modules.auth.models import Usuario
from app.modules.notificaciones import service
from app.modules.notificaciones.schemas import (
    NotificacionesBandejaResponse,
    NotificacionResponse,
)

AuthUserDep = Annotated[Usuario, Depends(get_current_user)]
DbDep = Annotated[Session, Depends(get_db)]

notificaciones_router = APIRouter(
    prefix="/notificaciones",
    tags=["Notificaciones Persistentes"],
)


@notificaciones_router.get(
    "",
    response_model=NotificacionesBandejaResponse,
    summary="Obtener historial de notificaciones y contador de no leídas (incluye alertas recibidas offline)",
)
def get_mis_notificaciones(
    current_user: AuthUserDep,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    solo_no_leidas: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    return service.list_user_notificaciones(
        db,
        usuario_id=current_user.id,
        limit=limit,
        solo_no_leidas=solo_no_leidas,
    )


@notificaciones_router.patch(
    "/{notificacion_id}/leer",
    response_model=NotificacionResponse,
    summary="Marcar una notificación como leída",
)
def marcar_leida(
    notificacion_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.mark_notificacion_leida(db, current_user.id, notificacion_id)


@notificaciones_router.post(
    "/leer-todas",
    summary="Marcar todas las notificaciones del usuario como leídas",
)
def marcar_todas_leidas(
    current_user: AuthUserDep,
    db: DbDep,
) -> dict[str, int]:
    updated = service.mark_all_leidas(db, current_user.id)
    return {"actualizadas": updated}


@notificaciones_router.delete(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Limpiar historial de notificaciones del usuario autenticado",
)
def limpiar_notificaciones(
    current_user: AuthUserDep,
    db: DbDep,
) -> Response:
    service.clear_user_notificaciones(db, current_user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
