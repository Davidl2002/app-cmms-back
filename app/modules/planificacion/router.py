from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_roles
from app.core.ws_manager import ws_manager
from app.modules.activos.schemas import PaginatedResponse
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.planificacion import service
from app.modules.planificacion.models import EstadoTarea
from app.modules.planificacion.schemas import (
    PlanificacionSemanalCreate,
    PlanificacionSemanalDetalleResponse,
    PlanificacionSemanalResumenResponse,
    PlanificacionSemanalUpdate,
    PlanificacionTareaCreate,
    PlanificacionTareaEstadoUpdate,
    PlanificacionTareaLoteCreate,
    PlanificacionTareaResponse,
    PlanificacionTareaUpdate,
)

AuthUserDep = Annotated[Usuario, Depends(get_current_user)]
AdminOrSuperDep = Annotated[
    Usuario,
    Depends(require_roles([RolUsuario.SUPERADMIN, RolUsuario.ADMIN])),
]
DbDep = Annotated[Session, Depends(get_db)]

planificacion_router = APIRouter(
    prefix="/planificacion",
    tags=["Planificación Semanal (RM-PSM-01)"],
)


async def _dispatch_ws_notifications(
    notifications: list[service.WsNotification],
) -> None:
    for item in notifications:
        if item.target_user_ids:
            await ws_manager.send_to_users(item.target_user_ids, item.payload)
        if item.target_role:
            await ws_manager.send_to_role(item.target_role, item.payload)


# =========================================================
# VISTA DEDICADA PARA TÉCNICOS
# =========================================================
@planificacion_router.get(
    "/mis-tareas",
    response_model=list[PlanificacionTareaResponse],
    summary="Listar tareas asignadas al usuario autenticado filtradas por fecha o semana",
)
def get_mis_tareas(
    current_user: AuthUserDep,
    db: DbDep,
    fecha: Annotated[date | None, Query(description="Fecha exacta programada (YYYY-MM-DD)")] = None,
    fecha_desde: Annotated[date | None, Query(description="Fecha inicial del rango")] = None,
    fecha_hasta: Annotated[date | None, Query(description="Fecha final del rango")] = None,
    anio: Annotated[int | None, Query(ge=2020, le=2100)] = None,
    numero_semana: Annotated[int | None, Query(ge=1, le=53)] = None,
    estado: Annotated[EstadoTarea | None, Query()] = None,
) -> Any:
    return service.list_tareas(
        db,
        anio=anio,
        numero_semana=numero_semana,
        fecha=fecha,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        responsable_id=current_user.id,
        estado=estado,
    )


# =========================================================
# SEMANAS OPERATIVAS (RM-PSM-01)
# =========================================================
@planificacion_router.get(
    "/semanas",
    response_model=PaginatedResponse[PlanificacionSemanalResumenResponse],
    summary="Listar semanas operativas con métricas de avance",
)
def get_semanas(
    _current_user: AuthUserDep,
    db: DbDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    anio: Annotated[int | None, Query(ge=2020, le=2100)] = None,
    numero_semana: Annotated[int | None, Query(ge=1, le=53)] = None,
) -> dict[str, Any]:
    return service.list_semanas(
        db,
        page=page,
        page_size=page_size,
        anio=anio,
        numero_semana=numero_semana,
    )


@planificacion_router.post(
    "/semanas",
    response_model=PlanificacionSemanalDetalleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear semana operativa (con tareas iniciales opcionales y notificación WebSocket)",
)
async def create_semana(
    payload: PlanificacionSemanalCreate,
    current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    semana, notifications = await run_in_threadpool(
        service.create_semana,
        db,
        payload,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return semana


@planificacion_router.get(
    "/semanas/periodo/{anio}/{numero_semana}",
    response_model=PlanificacionSemanalDetalleResponse,
    summary="Consultar planificación completa por año y número de semana",
)
def get_semana_por_periodo(
    anio: int,
    numero_semana: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.get_semana_por_anio_numero_or_404(db, anio=anio, numero_semana=numero_semana)


@planificacion_router.get(
    "/semanas/{planificacion_id}",
    response_model=PlanificacionSemanalDetalleResponse,
    summary="Obtener detalle completo de una semana con todas sus tareas y responsables",
)
def get_semana(
    planificacion_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.get_semana_detalle_or_404(db, planificacion_id)


@planificacion_router.patch(
    "/semanas/{planificacion_id}",
    response_model=PlanificacionSemanalDetalleResponse,
    summary="Actualizar fechas u observaciones de una semana operativa (ADMIN / SUPERADMIN)",
)
def update_semana(
    planificacion_id: int,
    payload: PlanificacionSemanalUpdate,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    return service.update_semana(db, planificacion_id, payload)


@planificacion_router.delete(
    "/semanas/{planificacion_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar semana operativa y sus tareas programadas (ADMIN / SUPERADMIN)",
)
def delete_semana(
    planificacion_id: int,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Response:
    service.delete_semana(db, planificacion_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =========================================================
# TAREAS DIARIAS Y ASIGNACIÓN N:M
# =========================================================
@planificacion_router.post(
    "/semanas/{planificacion_id}/tareas",
    response_model=PlanificacionTareaResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Programar una tarea diaria en la semana y notificar por WebSocket a los técnicos",
)
async def create_tarea_en_semana(
    planificacion_id: int,
    payload: PlanificacionTareaCreate,
    current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    tareas, notifications = await run_in_threadpool(
        service.create_tareas_en_semana,
        db,
        planificacion_id,
        [payload],
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return tareas[0]


@planificacion_router.post(
    "/semanas/{planificacion_id}/tareas/lote",
    response_model=list[PlanificacionTareaResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Programar múltiples tareas diarias en lote y notificar en tiempo real",
)
async def create_tareas_lote_en_semana(
    planificacion_id: int,
    payload: PlanificacionTareaLoteCreate,
    current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    tareas, notifications = await run_in_threadpool(
        service.create_tareas_en_semana,
        db,
        planificacion_id,
        payload.tareas,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return tareas


@planificacion_router.get(
    "/tareas",
    response_model=list[PlanificacionTareaResponse],
    summary="Consultar tareas planificadas con filtros por fecha, semana, responsable, activo o estado",
)
def get_tareas(
    _current_user: AuthUserDep,
    db: DbDep,
    planificacion_id: Annotated[int | None, Query(ge=1)] = None,
    anio: Annotated[int | None, Query(ge=2020, le=2100)] = None,
    numero_semana: Annotated[int | None, Query(ge=1, le=53)] = None,
    fecha: Annotated[date | None, Query()] = None,
    fecha_desde: Annotated[date | None, Query()] = None,
    fecha_hasta: Annotated[date | None, Query()] = None,
    responsable_id: Annotated[int | None, Query(ge=1)] = None,
    activo_id: Annotated[int | None, Query(ge=1)] = None,
    estado: Annotated[EstadoTarea | None, Query()] = None,
) -> Any:
    return service.list_tareas(
        db,
        planificacion_id=planificacion_id,
        anio=anio,
        numero_semana=numero_semana,
        fecha=fecha,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        responsable_id=responsable_id,
        activo_id=activo_id,
        estado=estado,
    )


@planificacion_router.get(
    "/tareas/{tarea_id}",
    response_model=PlanificacionTareaResponse,
    summary="Obtener detalle de una tarea planificada por ID",
)
def get_tarea(
    tarea_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.get_tarea_or_404(db, tarea_id)


@planificacion_router.patch(
    "/tareas/{tarea_id}",
    response_model=PlanificacionTareaResponse,
    summary="Actualizar o reasignar responsables de una tarea y emitir evento WebSocket",
)
async def update_tarea(
    tarea_id: int,
    payload: PlanificacionTareaUpdate,
    current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    tarea, notifications = await run_in_threadpool(
        service.update_tarea,
        db,
        tarea_id,
        payload,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return tarea


@planificacion_router.patch(
    "/tareas/{tarea_id}/estado",
    response_model=PlanificacionTareaResponse,
    summary="Actualizar estado operativo de una tarea (Técnico asignado o ADMIN/SUPERADMIN)",
)
async def update_tarea_estado(
    tarea_id: int,
    payload: PlanificacionTareaEstadoUpdate,
    current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    tarea, notifications = await run_in_threadpool(
        service.update_tarea_estado,
        db,
        tarea_id,
        payload.estado,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return tarea


@planificacion_router.post(
    "/tareas/{tarea_id}/pausar",
    response_model=PlanificacionTareaResponse,
    summary="Pausar ejecución de una tarea conservando el tiempo acumulado",
)
async def pausar_tarea(
    tarea_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    tarea, notifications = await run_in_threadpool(
        service.pausar_tarea,
        db,
        tarea_id,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return tarea


@planificacion_router.post(
    "/tareas/{tarea_id}/reanudar",
    response_model=PlanificacionTareaResponse,
    summary="Reanudar ejecución de una tarea previamente pausada",
)
async def reanudar_tarea(
    tarea_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    tarea, notifications = await run_in_threadpool(
        service.reanudar_tarea,
        db,
        tarea_id,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return tarea


@planificacion_router.delete(
    "/tareas/{tarea_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar tarea planificada (ADMIN / SUPERADMIN)",
)
def delete_tarea(
    tarea_id: int,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Response:
    service.delete_tarea(db, tarea_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
