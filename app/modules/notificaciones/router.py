from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Response, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_current_user
from app.core.ws_manager import ws_manager
from app.modules.auth.models import Usuario
from app.modules.notificaciones import service
from app.modules.notificaciones.schemas import (
    NotificacionesBandejaResponse,
    NotificacionResponse,
    PushSubscriptionIn,
    PushUnsubscribeIn,
    VapidPublicKeyResponse,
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
async def marcar_leida(
    notificacion_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    notif = service.mark_notificacion_leida(db, current_user.id, notificacion_id)
    await ws_manager.send_to_user(
        current_user.id,
        {"event": "notificacion.leida", "data": {"id": notificacion_id}},
    )
    return notif


@notificaciones_router.post(
    "/leer-todas",
    summary="Marcar todas las notificaciones del usuario como leídas",
)
async def marcar_todas_leidas(
    current_user: AuthUserDep,
    db: DbDep,
) -> dict[str, int]:
    updated = service.mark_all_leidas(db, current_user.id)
    await ws_manager.send_to_user(
        current_user.id,
        {"event": "notificacion.todas_leidas", "data": {}},
    )
    return {"actualizadas": updated}


@notificaciones_router.delete(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Limpiar historial de notificaciones del usuario autenticado",
)
async def limpiar_notificaciones(
    current_user: AuthUserDep,
    db: DbDep,
) -> Response:
    service.clear_user_notificaciones(db, current_user.id)
    await ws_manager.send_to_user(
        current_user.id,
        {"event": "notificacion.limpiadas", "data": {}},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@notificaciones_router.get(
    "/push/public-key",
    response_model=VapidPublicKeyResponse,
    summary="Obtener clave pública VAPID para suscripción Web Push",
)
def get_vapid_public_key(current_user: AuthUserDep) -> dict[str, str]:
    return {"public_key": settings.VAPID_PUBLIC_KEY}


@notificaciones_router.post(
    "/push/subscribe",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Registrar o actualizar suscripción Web Push del dispositivo actual",
)
def subscribe_push(
    payload: PushSubscriptionIn,
    current_user: AuthUserDep,
    db: DbDep,
    user_agent: Annotated[str | None, Header()] = None,
) -> Response:
    service.upsert_push_subscription(
        db=db,
        usuario_id=current_user.id,
        endpoint=payload.endpoint,
        p256dh=payload.keys.p256dh,
        auth=payload.keys.auth,
        user_agent=user_agent,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@notificaciones_router.post(
    "/push/unsubscribe",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar suscripción Web Push del dispositivo actual",
)
def unsubscribe_push(
    payload: PushUnsubscribeIn,
    current_user: AuthUserDep,
    db: DbDep,
) -> Response:
    service.delete_push_subscription(db, current_user.id, payload.endpoint)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
