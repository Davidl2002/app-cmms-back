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
from app.modules.bitacora import service
from app.modules.notificaciones.service import dispatch_and_persist_notifications
from app.modules.bitacora.models import PrioridadTarea
from app.modules.bitacora.schemas import (
    BitacoraCreate,
    BitacoraDetalleResponse,
    BitacoraEvidenciaResponse,
    BitacoraGenerarOTRequest,
    BitacoraResumenResponse,
    BitacoraUpdate,
)
from app.modules.planificacion.models import EstadoTarea
from app.modules.planificacion.service import WsNotification

AuthUserDep = Annotated[Usuario, Depends(get_current_user)]
AdminOrSuperDep = Annotated[
    Usuario,
    Depends(require_roles([RolUsuario.SUPERADMIN, RolUsuario.ADMIN])),
]
DbDep = Annotated[Session, Depends(get_db)]

bitacora_router = APIRouter(
    prefix="/bitacora",
    tags=["Bitácora de Mantenimiento (RM-BTM-01)"],
)


async def _dispatch_ws_notifications(notifications: list[WsNotification]) -> None:
    await dispatch_and_persist_notifications(notifications)


# =========================================================
# CONSULTA Y REGISTRO RÁPIDO EN BITÁCORA
# =========================================================
@bitacora_router.get(
    "",
    response_model=PaginatedResponse[BitacoraResumenResponse],
    summary="Listar registros de bitácora paginados y filtrables (fecha, semana, equipo, prioridad)",
)
def get_bitacora(
    current_user: AuthUserDep,
    db: DbDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    anio: Annotated[int | None, Query(ge=2020, le=2100)] = None,
    numero_semana: Annotated[int | None, Query(ge=1, le=53)] = None,
    fecha_desde: Annotated[date | None, Query()] = None,
    fecha_hasta: Annotated[date | None, Query()] = None,
    activo_id: Annotated[int | None, Query(ge=1)] = None,
    prioridad: Annotated[PrioridadTarea | None, Query()] = None,
    estado: Annotated[EstadoTarea | None, Query()] = None,
    tipo_mantenimiento: Annotated[TipoMantenimiento | None, Query()] = None,
    responsable_id: Annotated[int | None, Query(ge=1)] = None,
    tiene_ot: Annotated[
        bool | None,
        Query(description="true = escalados a OT formal; false = solo bitácora rápida"),
    ] = None,
    q: Annotated[
        str | None,
        Query(description="Buscar en equipo, hallazgo, actividad, observaciones o activo"),
    ] = None,
) -> dict[str, Any]:
    effective_responsable_id = (
        current_user.id if current_user.rol == RolUsuario.TECNICO else responsable_id
    )
    return service.list_bitacora(
        db,
        page=page,
        page_size=page_size,
        anio=anio,
        numero_semana=numero_semana,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        activo_id=activo_id,
        prioridad=prioridad,
        estado=estado,
        tipo_mantenimiento=tipo_mantenimiento,
        responsable_id=effective_responsable_id,
        tiene_ot=tiene_ot,
        q=q,
    )


@bitacora_router.get(
    "/mis-registros",
    response_model=PaginatedResponse[BitacoraResumenResponse],
    summary="Listar registros de bitácora donde participa el usuario autenticado",
)
def get_mis_registros_bitacora(
    current_user: AuthUserDep,
    db: DbDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    anio: Annotated[int | None, Query(ge=2020, le=2100)] = None,
    numero_semana: Annotated[int | None, Query(ge=1, le=53)] = None,
    fecha_desde: Annotated[date | None, Query()] = None,
    fecha_hasta: Annotated[date | None, Query()] = None,
    prioridad: Annotated[PrioridadTarea | None, Query()] = None,
    estado: Annotated[EstadoTarea | None, Query()] = None,
    tipo_mantenimiento: Annotated[TipoMantenimiento | None, Query()] = None,
    tiene_ot: Annotated[bool | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
) -> dict[str, Any]:
    return service.list_bitacora(
        db,
        page=page,
        page_size=page_size,
        anio=anio,
        numero_semana=numero_semana,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        prioridad=prioridad,
        estado=estado,
        tipo_mantenimiento=tipo_mantenimiento,
        tiene_ot=tiene_ot,
        q=q,
        responsable_id=current_user.id,
    )


@bitacora_router.post(
    "",
    response_model=BitacoraDetalleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Registrar mantenimiento no planificado o hallazgo diario con múltiples responsables",
)
async def create_bitacora(
    payload: BitacoraCreate,
    current_user: AuthUserDep,
    db: DbDep,
) -> BitacoraDetalleResponse:
    registro, notifications = await run_in_threadpool(
        service.create_bitacora,
        db,
        payload,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return service.serialize_bitacora_detalle(registro)


@bitacora_router.get(
    "/{bitacora_id}",
    response_model=BitacoraDetalleResponse,
    summary="Obtener detalle de un registro de bitácora con responsables, OT enlazada y URLs firmadas",
)
def get_bitacora_detalle(
    bitacora_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> BitacoraDetalleResponse:
    registro = service.get_bitacora_or_404(db, bitacora_id)
    return service.serialize_bitacora_detalle(registro)


@bitacora_router.patch(
    "/{bitacora_id}",
    response_model=BitacoraDetalleResponse,
    summary="Actualizar hallazgo, actividad, estado, tiempo invertido o responsables",
)
def update_bitacora(
    bitacora_id: int,
    payload: BitacoraUpdate,
    current_user: AuthUserDep,
    db: DbDep,
) -> BitacoraDetalleResponse:
    registro = service.update_bitacora(db, bitacora_id, payload, current_user)
    return service.serialize_bitacora_detalle(registro)


@bitacora_router.post(
    "/{bitacora_id}/iniciar",
    response_model=BitacoraDetalleResponse,
    summary="Iniciar temporizador de trabajo en bitácora (EN_PROCESO)",
)
def iniciar_bitacora(
    bitacora_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> BitacoraDetalleResponse:
    registro = service.iniciar_bitacora(db, bitacora_id, current_user)
    return service.serialize_bitacora_detalle(registro)


@bitacora_router.post(
    "/{bitacora_id}/pausar",
    response_model=BitacoraDetalleResponse,
    summary="Pausar temporizador de trabajo en bitácora acumulando el tramo",
)
def pausar_bitacora(
    bitacora_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> BitacoraDetalleResponse:
    registro = service.pausar_bitacora(db, bitacora_id, current_user)
    return service.serialize_bitacora_detalle(registro)


@bitacora_router.post(
    "/{bitacora_id}/reanudar",
    response_model=BitacoraDetalleResponse,
    summary="Reanudar temporizador de trabajo en bitácora",
)
def reanudar_bitacora(
    bitacora_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> BitacoraDetalleResponse:
    registro = service.reanudar_bitacora(db, bitacora_id, current_user)
    return service.serialize_bitacora_detalle(registro)


@bitacora_router.post(
    "/{bitacora_id}/completar",
    response_model=BitacoraDetalleResponse,
    summary="Completar registro de bitácora (requiere al menos 1 fotografía)",
)
def completar_bitacora(
    bitacora_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> BitacoraDetalleResponse:
    registro = service.completar_bitacora(db, bitacora_id, current_user)
    return service.serialize_bitacora_detalle(registro)


@bitacora_router.delete(
    "/{bitacora_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar registro de bitácora sin OT enlazada y limpiar sus fotos en MinIO (ADMIN+)",
)
def delete_bitacora(
    bitacora_id: int,
    current_user: AdminOrSuperDep,
    db: DbDep,
) -> Response:
    service.delete_bitacora(db, bitacora_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =========================================================
# EVIDENCIAS FOTOGRÁFICAS DIRECTAS (MINIO PREFIJO bitacora/)
# =========================================================
@bitacora_router.get(
    "/{bitacora_id}/evidencias",
    response_model=list[BitacoraEvidenciaResponse],
    summary="Listar fotografías de un registro de bitácora con URLs firmadas renovadas",
)
def get_bitacora_evidencias(
    bitacora_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> list[BitacoraEvidenciaResponse]:
    registro = service.get_bitacora_or_404(db, bitacora_id)
    return [service.serialize_bitacora_evidencia(ev) for ev in registro.evidencias]


@bitacora_router.post(
    "/{bitacora_id}/evidencias",
    response_model=BitacoraEvidenciaResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Subir evidencia fotográfica rápida a MinIO (prefijo bitacora/)",
)
async def upload_bitacora_evidencia(
    bitacora_id: int,
    current_user: AuthUserDep,
    db: DbDep,
    archivo: Annotated[UploadFile, File(description="Fotografía de evidencia (JPEG, PNG, WEBP, HEIC)")],
    observacion: Annotated[
        str | None,
        Form(description="Nota u observación opcional sobre la fotografía"),
    ] = None,
) -> BitacoraEvidenciaResponse:
    file_bytes = await archivo.read()
    return await run_in_threadpool(
        service.upload_bitacora_evidencia,
        db,
        bitacora_id,
        file_bytes,
        archivo.filename or "evidencia_bitacora.jpg",
        archivo.content_type or "application/octet-stream",
        observacion,
        current_user,
    )


@bitacora_router.delete(
    "/{bitacora_id}/evidencias/{evidencia_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar fotografía de evidencia de bitácora en PostgreSQL y MinIO",
)
def delete_bitacora_evidencia(
    bitacora_id: int,
    evidencia_id: int,
    current_user: AuthUserDep,
    db: DbDep,
) -> Response:
    service.delete_bitacora_evidencia(db, bitacora_id, evidencia_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =========================================================
# ESCALAMIENTO A ORDEN DE TRABAJO FORMAL
# =========================================================
@bitacora_router.post(
    "/{bitacora_id}/generar-ot",
    response_model=BitacoraDetalleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Escalar registro de bitácora creando una OT formal correlativa y enlazando su ot_id",
)
async def generar_ot_desde_bitacora(
    bitacora_id: int,
    current_user: AuthUserDep,
    db: DbDep,
    payload: BitacoraGenerarOTRequest | None = None,
) -> BitacoraDetalleResponse:
    req_data = payload or BitacoraGenerarOTRequest()
    registro, notifications = await run_in_threadpool(
        service.escalar_bitacora_a_ot,
        db,
        bitacora_id,
        req_data,
        current_user,
    )
    await _dispatch_ws_notifications(notifications)
    return service.serialize_bitacora_detalle(registro)
