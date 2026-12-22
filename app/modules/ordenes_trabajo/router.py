from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_roles
from app.core.ws_manager import ws_manager
from app.modules.activos.models import TipoMantenimiento
from app.modules.activos.schemas import PaginatedResponse
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.notificaciones.service import dispatch_and_persist_notifications
from app.modules.ordenes_trabajo import service
from app.modules.ordenes_trabajo.models import EstadoOT
from app.modules.ordenes_trabajo.schemas import (
    OrdenTrabajoCreate,
    OrdenTrabajoDetalleResponse,
    OrdenTrabajoResumenResponse,
    OrdenTrabajoUpdate,
    OTAprobarRequest,
    OTChecklistItemCreate,
    OTChecklistItemResponse,
    OTChecklistItemUpdate,
    OTEnviarAprobacionRequest,
    OTEvidenciaResponse,
    OTRechazarRequest,
    OTVerificarRequest,
)
from app.modules.planificacion.service import WsNotification

AuthUserDep = Annotated[Usuario, Depends(get_current_user)]
AdminOnlyDep = Annotated[
    Usuario,
    Depends(require_roles([RolUsuario.ADMIN])),
]
AdminOrSuperDep = Annotated[
    Usuario,
    Depends(require_roles([RolUsuario.SUPERADMIN, RolUsuario.ADMIN])),
]
VerificadorOnlyDep = Annotated[
    Usuario,
    Depends(require_roles([RolUsuario.VERIFICADOR])),
]
ReviewerDep = Annotated[
    Usuario,
    Depends(
        require_roles([RolUsuario.SUPERADMIN, RolUsuario.ADMIN, RolUsuario.VERIFICADOR])
    ),
]
DbDep = Annotated[Session, Depends(get_db)]

ot_router = APIRouter(
    prefix="/ot",
    tags=["Órdenes de Trabajo (RM-OTC-01)"],
)


async def _dispatch_ws_notifications(notifications: list[WsNotification]) -> None:
    await dispatch_and_persist_notifications(notifications)


# =========================================================
# CONSULTAS Y GESTIÓN PRINCIPAL DE OT
# =========================================================
@ot_router.get(
    "",
    response_model=PaginatedResponse[OrdenTrabajoResumenResponse],
    summary="Listar Órdenes de Trabajo paginadas y filtrables",
)
def get_ordenes_trabajo(
    _current_user: AuthUserDep,
    db: DbDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    estado: Annotated[EstadoOT | None, Query()] = None,
    tipo_mantenimiento: Annotated[TipoMantenimiento | None, Query()] = None,
    activo_id: Annotated[int | None, Query(ge=1)] = None,
    realizado_por_id: Annotated[int | None, Query(ge=1)] = None,
    fecha_desde: Annotated[date | None, Query()] = None,
    fecha_hasta: Annotated[date | None, Query()] = None,
    pendiente_firma: Annotated[
        str | None,
        Query(description="Filtrar bandeja de firmas pendientes: 'ADMIN' o 'VERIFICADOR'"),
    ] = None,
    q: Annotated[
        str | None,
        Query(description="Buscar por código OT, código equipo, área o reporte"),
    ] = None,
) -> dict[str, Any]:
    return service.list_ordenes_trabajo(
        db,
        page=page,
        page_size=page_size,
        estado=estado,
        tipo_mantenimiento=tipo_mantenimiento,
        activo_id=activo_id,
        realizado_por_id=realizado_por_id,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        pendiente_firma=pendiente_firma,
        q=q,
    )


@ot_router.get(
    "/mis-ots",
    response_model=PaginatedResponse[OrdenTrabajoResumenResponse],
    summary="Listar Órdenes de Trabajo asignadas/realizadas por el técnico autenticado",
)
def get_mis_ordenes_trabajo(
    current_user: AuthUserDep,
    db: DbDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    estado: Annotated[EstadoOT | None, Query()] = None,
) -> dict[str, Any]:
    return service.list_ordenes_trabajo(
        db,
        page=page,
        page_size=page_size,
        estado=estado,
        realizado_por_id=current_user.id,
    )


@ot_router.get(
    "/tareas-asignadas",
    response_model=dict[int, str],
    summary="Mapa de planificacion_tarea_id -> codigo_ot para evitar doble asignación a OTs",
)
def get_tareas_asignadas_en_ot(
    _current_user: AuthUserDep,
    db: DbDep,
) -> dict[int, str]:
    return service.get_assigned_planificacion_tareas_map(db)


@ot_router.post(
    "",
    response_model=OrdenTrabajoDetalleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear Orden de Trabajo con código correlativo y checklist automático (Jefe Mtto)",
)
async def create_orden_trabajo(
    payload: OrdenTrabajoCreate,
    current_user: AdminOrSuperDep,
    db: DbDep,
) -> OrdenTrabajoDetalleResponse:
    ot, notifications = await run_in_threadpool(
        service.create_orden_trabajo,
        db,
        payload,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return service.serialize_ot_detalle(ot, db)


@ot_router.get(
    "/{ot_id}",
    response_model=OrdenTrabajoDetalleResponse,
    summary="Obtener detalle completo de una OT (incluye checklist, firmas y evidencias con URL firmada)",
)
def get_orden_trabajo(
    ot_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> OrdenTrabajoDetalleResponse:
    ot = service.get_ot_or_404(db, ot_id)
    return service.serialize_ot_detalle(ot, db)


@ot_router.patch(
    "/{ot_id}",
    response_model=OrdenTrabajoDetalleResponse,
    summary="Actualizar reporte, observaciones, unidades o datos de la OT",
)
def update_orden_trabajo(
    ot_id: int,
    payload: OrdenTrabajoUpdate,
    current_user: AuthUserDep,
    db: DbDep,
) -> OrdenTrabajoDetalleResponse:
    ot = service.update_orden_trabajo(db, ot_id, payload, current_user)
    return service.serialize_ot_detalle(ot, db)


@ot_router.delete(
    "/{ot_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar una OT no cerrada y limpiar sus fotografías en MinIO (ADMIN / SUPERADMIN)",
)
def delete_orden_trabajo(
    ot_id: int,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Response:
    service.delete_orden_trabajo(db, ot_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =========================================================
# CHECKLIST OPERATIVO
# =========================================================
@ot_router.post(
    "/{ot_id}/checklist",
    response_model=OTChecklistItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Agregar un ítem adicional al checklist de la OT",
)
def add_checklist_item(
    ot_id: int,
    payload: OTChecklistItemCreate,
    current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.add_checklist_item(db, ot_id, payload, current_user)


@ot_router.patch(
    "/{ot_id}/checklist/{item_id}",
    response_model=OTChecklistItemResponse,
    summary="Marcar/desmarcar ítem del checklist registrando auditoría de usuario y fecha",
)
def update_checklist_item(
    ot_id: int,
    item_id: int,
    payload: OTChecklistItemUpdate,
    current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.update_checklist_item(db, ot_id, item_id, payload, current_user)


@ot_router.delete(
    "/{ot_id}/checklist/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar un ítem del checklist de una OT abierta/en proceso (ADMIN)",
)
def delete_checklist_item(
    ot_id: int,
    item_id: int,
    current_user: AdminOrSuperDep,
    db: DbDep,
) -> Response:
    service.delete_checklist_item(db, ot_id, item_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =========================================================
# EVIDENCIAS FOTOGRÁFICAS (MULTIPART -> MINIO S3)
# =========================================================
@ot_router.get(
    "/{ot_id}/evidencias",
    response_model=list[OTEvidenciaResponse],
    summary="Listar evidencias fotográficas de la OT con URLs firmadas renovadas",
)
def get_ot_evidencias(
    ot_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> list[OTEvidenciaResponse]:
    ot = service.get_ot_or_404(db, ot_id)
    return [service.serialize_evidencia(ev) for ev in ot.evidencias]


@ot_router.post(
    "/{ot_id}/evidencias",
    response_model=OTEvidenciaResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Subir fotografía de evidencia a MinIO (prefijo ot/) y obtener URL firmada",
)
async def upload_ot_evidencia(
    ot_id: int,
    current_user: AuthUserDep,
    db: DbDep,
    archivo: Annotated[UploadFile, File(description="Fotografía de evidencia (JPEG, PNG, WEBP, HEIC)")],
    observacion: Annotated[str | None, Form(description="Descripción técnica opcional")] = None,
    area_equipo_detalle: Annotated[
        str | None,
        Form(description="Detalle específico de la parte o zona fotografiada"),
    ] = None,
) -> OTEvidenciaResponse:
    file_bytes = await archivo.read()
    return await run_in_threadpool(
        service.upload_ot_evidencia,
        db,
        ot_id,
        file_bytes,
        archivo.filename or "evidencia.jpg",
        archivo.content_type or "application/octet-stream",
        observacion,
        area_equipo_detalle,
        current_user,
    )


@ot_router.delete(
    "/{ot_id}/evidencias/{evidencia_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar evidencia fotográfica de PostgreSQL y MinIO",
)
def delete_ot_evidencia(
    ot_id: int,
    evidencia_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> Response:
    service.delete_ot_evidencia(db, ot_id, evidencia_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =========================================================
# MÁQUINA DE ESTADOS Y FIRMAS DIGITALES
# =========================================================
@ot_router.post(
    "/{ot_id}/iniciar",
    response_model=OrdenTrabajoDetalleResponse,
    summary="Transición ABIERTA -> EN_PROCESO registrando fecha_inicio",
)
def iniciar_ot(
    ot_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> OrdenTrabajoDetalleResponse:
    ot = service.iniciar_ot(db, ot_id, current_user)
    return service.serialize_ot_detalle(ot, db)


@ot_router.post(
    "/{ot_id}/enviar-aprobacion",
    response_model=OrdenTrabajoDetalleResponse,
    summary="Firma del Técnico -> PENDIENTE_APROBACION y notificación WebSocket a ADMIN",
)
async def enviar_ot_a_aprobacion(
    ot_id: int,
    current_user: AuthUserDep,
    db: DbDep,
    payload: OTEnviarAprobacionRequest | None = None,
) -> OrdenTrabajoDetalleResponse:
    req_data = payload or OTEnviarAprobacionRequest()
    ot, notifications = await run_in_threadpool(
        service.enviar_ot_a_aprobacion,
        db,
        ot_id,
        req_data,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return service.serialize_ot_detalle(ot, db)


@ot_router.post(
    "/{ot_id}/aprobar",
    response_model=OrdenTrabajoDetalleResponse,
    summary="Firma exclusiva del Jefe de Mantenimiento (ADMIN) y notificación a VERIFICADOR",
)
async def aprobar_ot(
    ot_id: int,
    current_user: AdminOnlyDep,
    db: DbDep,
    payload: OTAprobarRequest | None = None,
) -> OrdenTrabajoDetalleResponse:
    req_data = payload or OTAprobarRequest()
    ot, notifications = await run_in_threadpool(
        service.aprobar_ot_jefe_mtto,
        db,
        ot_id,
        req_data,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return service.serialize_ot_detalle(ot, db)


@ot_router.post(
    "/{ot_id}/verificar",
    response_model=OrdenTrabajoDetalleResponse,
    summary="Firma exclusiva de Inocuidad / Calidad (VERIFICADOR) -> CERRADA",
)
async def verificar_y_cerrar_ot(
    ot_id: int,
    current_user: VerificadorOnlyDep,
    db: DbDep,
    payload: OTVerificarRequest | None = None,
) -> OrdenTrabajoDetalleResponse:
    req_data = payload or OTVerificarRequest()
    ot, notifications = await run_in_threadpool(
        service.verificar_y_cerrar_ot,
        db,
        ot_id,
        req_data,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return service.serialize_ot_detalle(ot, db)


@ot_router.post(
    "/{ot_id}/observar",
    response_model=OrdenTrabajoDetalleResponse,
    summary="Devolver OT a EN_PROCESO con observaciones de revisión (ADMIN / VERIFICADOR)",
)
async def observar_ot(
    ot_id: int,
    payload: OTRechazarRequest,
    current_user: ReviewerDep,
    db: DbDep,
) -> OrdenTrabajoDetalleResponse:
    ot, notifications = await run_in_threadpool(
        service.rechazar_ot,
        db,
        ot_id,
        payload,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return service.serialize_ot_detalle(ot, db)


@ot_router.post(
    "/{ot_id}/reabrir",
    response_model=OrdenTrabajoDetalleResponse,
    summary="Reabrir una OT (cerrada o pendiente) a EN_PROCESO para que los técnicos puedan editarla (ADMIN)",
)
async def reabrir_ot(
    ot_id: int,
    current_user: AdminOrSuperDep,
    db: DbDep,
    payload: OTRechazarRequest | None = None,
) -> OrdenTrabajoDetalleResponse:
    motivo = payload.motivo if payload else "Reabierta por Jefatura de Mantenimiento para completar información."
    ot, notifications = await run_in_threadpool(
        service.reabrir_ot,
        db,
        ot_id,
        motivo,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return service.serialize_ot_detalle(ot, db)
