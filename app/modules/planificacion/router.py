from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_roles
from app.core.ws_manager import ws_manager
from app.modules.activos.schemas import PaginatedResponse
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.notificaciones.service import dispatch_and_persist_notifications
from app.modules.planificacion import service
from app.modules.planificacion.models import EstadoTarea
from app.modules.planificacion.schemas import (
    HorarioTecnicoLoteUpsert,
    HorarioTecnicoResponse,
    MoverTareasSemanaRequest,
    MoverTareasSemanaResponse,
    PlanificacionHistorialResponse,
    PlanificacionSemanalCreate,
    PlanificacionSemanalDetalleResponse,
    PlanificacionSemanalResumenResponse,
    PlanificacionSemanalUpdate,
    PlanificacionTareaCreate,
    PlanificacionTareaEstadoUpdate,
    PlanificacionTareaEvidenciaFotoResponse,
    PlanificacionTareaEvidenciasResponse,
    PlanificacionTareaEvidenciasUpdate,
    PlanificacionTareaLoteCreate,
    PlanificacionTareaManualCreate,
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
    await dispatch_and_persist_notifications(notifications)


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


@planificacion_router.post(
    "/tareas/manual",
    response_model=PlanificacionTareaResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear actividad manual propia (técnico o jefe, sin Plan Maestro)",
)
async def create_tarea_manual(
    payload: PlanificacionTareaManualCreate,
    current_user: Annotated[
        Usuario,
        Depends(require_roles([RolUsuario.TECNICO, RolUsuario.ADMIN, RolUsuario.SUPERADMIN])),
    ],
    db: DbDep,
) -> Any:
    tarea, notifications = await run_in_threadpool(
        service.create_tarea_manual,
        db,
        payload,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return tarea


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


@planificacion_router.get(
    "/tareas/{tarea_id}/evidencias",
    response_model=PlanificacionTareaEvidenciasResponse,
    summary="Obtener observaciones, fotos y firma del técnico de una tarea planificada",
)
def get_tarea_evidencias(
    tarea_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.get_tarea_evidencias(db, tarea_id, current_user)


@planificacion_router.put(
    "/tareas/{tarea_id}/evidencias",
    response_model=PlanificacionTareaEvidenciasResponse,
    summary="Guardar observación y firma (solo 1.er técnico asignado) de una tarea planificada",
)
def update_tarea_evidencias(
    tarea_id: int,
    payload: PlanificacionTareaEvidenciasUpdate,
    current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.update_tarea_evidencias(db, tarea_id, payload, current_user)


@planificacion_router.post(
    "/tareas/{tarea_id}/evidencias/fotos",
    response_model=PlanificacionTareaEvidenciaFotoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Subir foto de evidencia a una tarea planificada",
)
def upload_tarea_evidencia_foto(
    tarea_id: int,
    current_user: AuthUserDep,
    db: DbDep,
    file: UploadFile = File(...),
) -> Any:
    return service.upload_tarea_evidencia_foto(db, tarea_id, file, current_user)


@planificacion_router.delete(
    "/tareas/{tarea_id}/evidencias/fotos/{evidencia_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar foto de evidencia de una tarea planificada",
)
def delete_tarea_evidencia_foto(
    tarea_id: int,
    evidencia_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> Response:
    service.delete_tarea_evidencia_foto(db, tarea_id, evidencia_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =========================================================
# HORARIOS DE TRABAJO POR TÉCNICO Y DÍA
# =========================================================
@planificacion_router.get(
    "/horarios",
    response_model=list[HorarioTecnicoResponse],
    summary="Listar horarios de trabajo por rango de fechas (técnicos ven solo los suyos)",
)
def get_horarios_tecnicos(
    current_user: AuthUserDep,
    db: DbDep,
    fecha_desde: Annotated[date | None, Query()] = None,
    fecha_hasta: Annotated[date | None, Query()] = None,
    usuario_id: Annotated[int | None, Query(ge=1)] = None,
) -> list[Any]:
    effective_uid = current_user.id if current_user.rol == RolUsuario.TECNICO else usuario_id
    return service.list_horarios_tecnicos(
        db,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        usuario_id=effective_uid,
    )


@planificacion_router.put(
    "/horarios",
    response_model=list[HorarioTecnicoResponse],
    summary="Asignar o actualizar horarios de trabajo en lote (Jefe / Superadmin)",
)
async def upsert_horarios_lote(
    payload: HorarioTecnicoLoteUpsert,
    current_user: AdminOrSuperDep,
    db: DbDep,
) -> list[Any]:
    horarios, notifications = await run_in_threadpool(
        service.upsert_horarios_lote,
        db,
        payload,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return horarios


@planificacion_router.delete(
    "/horarios/{horario_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar un horario asignado",
)
def delete_horario_tecnico(
    horario_id: int,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Response:
    service.delete_horario_tecnico(db, horario_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@planificacion_router.get(
    "/semanas/{planificacion_id}/historial",
    response_model=list[PlanificacionHistorialResponse],
    summary="Historial de auditoría de cambios y reprogramaciones de la semana",
)
def get_semana_historial(
    planificacion_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> list[Any]:
    return service.list_semana_historial(db, planificacion_id)


@planificacion_router.post(
    "/tareas/mover-semana",
    response_model=MoverTareasSemanaResponse,
    summary="Mover tareas no completadas a otra semana dejando registro en auditoría",
)
def mover_tareas_a_semana(
    payload: MoverTareasSemanaRequest,
    current_user: AdminOrSuperDep,
    db: DbDep,
) -> dict[str, Any]:
    return service.mover_tareas_a_semana(db, payload, current_user)
