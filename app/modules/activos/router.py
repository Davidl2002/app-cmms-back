from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_roles
from app.modules.activos import service
from app.modules.activos.models import EstadoActivo, NivelCriticidad, TipoMantenimiento
from app.modules.activos.schemas import (
    ActivoCreate,
    ActivoResponse,
    ActivoUpdate,
    CategoriaActivoCreate,
    CategoriaActivoResponse,
    CategoriaActivoUpdate,
    GrupoOtResumenResponse,
    PaginatedResponse,
    PlanMaestroTareaCreate,
    PlanMaestroTareaResponse,
    PlanMaestroTareaUpdate,
    UbicacionCreate,
    UbicacionResponse,
    UbicacionUpdate,
)
from app.modules.auth.models import RolUsuario, Usuario

AuthUserDep = Annotated[Usuario, Depends(get_current_user)]
AdminOrSuperDep = Annotated[
    Usuario,
    Depends(require_roles([RolUsuario.SUPERADMIN, RolUsuario.ADMIN])),
]
DbDep = Annotated[Session, Depends(get_db)]

ubicaciones_router = APIRouter(prefix="/ubicaciones", tags=["Activos - Ubicaciones"])
categorias_router = APIRouter(prefix="/categorias-activo", tags=["Activos - Categorías"])
activos_router = APIRouter(prefix="/activos", tags=["Activos y Equipos"])
plan_maestro_router = APIRouter(prefix="/plan-maestro", tags=["Plan Maestro"])


# =========================================================
# UBICACIONES
# =========================================================
@ubicaciones_router.get(
    "",
    response_model=PaginatedResponse[UbicacionResponse],
    summary="Listar ubicaciones paginadas y filtrables",
)
def get_ubicaciones(
    _current_user: AuthUserDep,
    db: DbDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
    area_madre: Annotated[str | None, Query(description="Filtrar por área madre")] = None,
    q: Annotated[str | None, Query(description="Buscar por código, nombre o área madre")] = None,
) -> dict[str, Any]:
    return service.list_ubicaciones(
        db,
        page=page,
        page_size=page_size,
        area_madre=area_madre,
        q=q,
    )


@ubicaciones_router.get(
    "/{codigo}",
    response_model=UbicacionResponse,
    summary="Obtener detalle de una ubicación por código",
)
def get_ubicacion(
    codigo: str,
    _current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.get_ubicacion_or_404(db, codigo)


@ubicaciones_router.post(
    "",
    response_model=UbicacionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear nueva ubicación (ADMIN / SUPERADMIN)",
)
def create_ubicacion(
    payload: UbicacionCreate,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    return service.create_ubicacion(db, payload)


@ubicaciones_router.patch(
    "/{codigo}",
    response_model=UbicacionResponse,
    summary="Actualizar ubicación existente (ADMIN / SUPERADMIN)",
)
def update_ubicacion(
    codigo: str,
    payload: UbicacionUpdate,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    return service.update_ubicacion(db, codigo, payload)


@ubicaciones_router.delete(
    "/{codigo}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar ubicación sin activos asociados (ADMIN / SUPERADMIN)",
)
def delete_ubicacion(
    codigo: str,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Response:
    service.delete_ubicacion(db, codigo)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =========================================================
# CATEGORÍAS DE ACTIVO
# =========================================================
@categorias_router.get(
    "",
    response_model=PaginatedResponse[CategoriaActivoResponse],
    summary="Listar categorías de activo paginadas",
)
def get_categorias_activo(
    _current_user: AuthUserDep,
    db: DbDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
    q: Annotated[str | None, Query(description="Buscar por código o nombre")] = None,
) -> dict[str, Any]:
    return service.list_categorias_activo(db, page=page, page_size=page_size, q=q)


@categorias_router.get(
    "/{codigo}",
    response_model=CategoriaActivoResponse,
    summary="Obtener categoría de activo por código",
)
def get_categoria_activo(
    codigo: str,
    _current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.get_categoria_or_404(db, codigo)


@categorias_router.post(
    "",
    response_model=CategoriaActivoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear nueva categoría de activo (ADMIN / SUPERADMIN)",
)
def create_categoria_activo(
    payload: CategoriaActivoCreate,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    return service.create_categoria_activo(db, payload)


@categorias_router.patch(
    "/{codigo}",
    response_model=CategoriaActivoResponse,
    summary="Actualizar categoría de activo (ADMIN / SUPERADMIN)",
)
def update_categoria_activo(
    codigo: str,
    payload: CategoriaActivoUpdate,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    return service.update_categoria_activo(db, codigo, payload)


@categorias_router.delete(
    "/{codigo}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar categoría sin activos asociados (ADMIN / SUPERADMIN)",
)
def delete_categoria_activo(
    codigo: str,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Response:
    service.delete_categoria_activo(db, codigo)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =========================================================
# ACTIVOS Y EQUIPOS
# =========================================================
@activos_router.get(
    "",
    response_model=PaginatedResponse[ActivoResponse],
    summary="Listar activos paginados y filtrables (incluye soporte de activos agrupados)",
)
def get_activos(
    _current_user: AuthUserDep,
    db: DbDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    ubicacion_codigo: Annotated[str | None, Query(description="Código de ubicación (ej. ZH, SE)")] = None,
    categoria_codigo: Annotated[str | None, Query(description="Código de categoría (ej. EQ, INF)")] = None,
    criticidad: Annotated[NivelCriticidad | None, Query(description="Criticidad A, B o C")] = None,
    estado: Annotated[EstadoActivo | None, Query(description="Estado operativo del activo")] = None,
    es_grupo: Annotated[bool | None, Query(description="Filtrar activos agrupados (ej. Coches de Secado)")] = None,
    tipo_activo: Annotated[str | None, Query(description="Filtrar por tipo de activo")] = None,
    q: Annotated[str | None, Query(description="Buscar por código, nombre, marca, modelo o serie")] = None,
) -> dict[str, Any]:
    return service.list_activos(
        db,
        page=page,
        page_size=page_size,
        ubicacion_codigo=ubicacion_codigo,
        categoria_codigo=categoria_codigo,
        criticidad=criticidad,
        estado=estado,
        es_grupo=es_grupo,
        tipo_activo=tipo_activo,
        q=q,
    )


@activos_router.get(
    "/{activo_id}",
    response_model=ActivoResponse,
    summary="Obtener detalle completo de un activo por ID",
)
def get_activo(
    activo_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.get_activo_or_404(db, activo_id)


@activos_router.get(
    "/{activo_id}/plan-maestro",
    response_model=PaginatedResponse[PlanMaestroTareaResponse],
    summary="Listar tareas del Plan Maestro asociadas a un activo específico",
)
def get_tareas_por_activo(
    activo_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
    frecuencia: Annotated[str | None, Query(description="Filtrar por frecuencia")] = None,
    especialidad: Annotated[str | None, Query(description="Filtrar por especialidad")] = None,
) -> dict[str, Any]:
    service.get_activo_or_404(db, activo_id)
    return service.list_plan_maestro(
        db,
        page=page,
        page_size=page_size,
        activo_id=activo_id,
        frecuencia=frecuencia,
        especialidad=especialidad,
    )


@activos_router.post(
    "",
    response_model=ActivoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Dar de alta un nuevo activo o grupo de activos (ADMIN / SUPERADMIN)",
)
def create_activo(
    payload: ActivoCreate,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    return service.create_activo(db, payload)


@activos_router.patch(
    "/{activo_id}",
    response_model=ActivoResponse,
    summary="Actualizar datos, estado, criticidad o cantidad de un activo (ADMIN / SUPERADMIN)",
)
def update_activo(
    activo_id: int,
    payload: ActivoUpdate,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    return service.update_activo(db, activo_id, payload)


@activos_router.delete(
    "/{activo_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar activo sin registros históricos asociados (ADMIN / SUPERADMIN)",
)
def delete_activo(
    activo_id: int,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Response:
    service.delete_activo(db, activo_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =========================================================
# PLAN MAESTRO DE MANTENIMIENTO
# =========================================================
@plan_maestro_router.get(
    "",
    response_model=PaginatedResponse[PlanMaestroTareaResponse],
    summary="Consultar Plan Maestro paginado y filtrable por activo, especialidad, frecuencia y grupo_ot",
)
def get_plan_maestro(
    _current_user: AuthUserDep,
    db: DbDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
    activo_id: Annotated[int | None, Query(description="ID del activo")] = None,
    codigo_activo: Annotated[str | None, Query(description="Código del activo (ej. AF-EQ-0001)")] = None,
    ubicacion_codigo: Annotated[str | None, Query(description="Filtrar por ubicación del activo")] = None,
    especialidad: Annotated[str | None, Query(description="MECANICO, ELECTRICO, OPERATIVO, etc.")] = None,
    frecuencia: Annotated[str | None, Query(description="DIARIA, SEMANAL, MENSUAL, 250 HORAS, etc.")] = None,
    grupo_ot: Annotated[str | None, Query(description="Código de agrupación OT (ej. GA-001)")] = None,
    solo_con_grupo_ot: Annotated[
        bool | None,
        Query(description="true = solo tareas con grupo_ot válido; false = solo tareas individuales"),
    ] = None,
    tipo_mantenimiento: Annotated[TipoMantenimiento | None, Query()] = None,
    estado: Annotated[str | None, Query(description="Estado de la tarea (ej. VALIDADO)")] = None,
    requiere_equipo_parado: Annotated[bool | None, Query()] = None,
    q: Annotated[str | None, Query(description="Buscar en código, actividad, grupo_ot o nombre de activo")] = None,
) -> dict[str, Any]:
    return service.list_plan_maestro(
        db,
        page=page,
        page_size=page_size,
        activo_id=activo_id,
        codigo_activo=codigo_activo,
        ubicacion_codigo=ubicacion_codigo,
        especialidad=especialidad,
        frecuencia=frecuencia,
        grupo_ot=grupo_ot,
        solo_con_grupo_ot=solo_con_grupo_ot,
        tipo_mantenimiento=tipo_mantenimiento,
        estado=estado,
        requiere_equipo_parado=requiere_equipo_parado,
        q=q,
    )


@plan_maestro_router.get(
    "/grupos-ot",
    response_model=list[GrupoOtResumenResponse],
    summary="Listar grupos de OT válidos del Plan Maestro con conteo de actividades",
)
def get_grupos_ot(
    _current_user: AuthUserDep,
    db: DbDep,
    activo_id: Annotated[int | None, Query(description="Filtrar grupos por activo_id")] = None,
) -> list[GrupoOtResumenResponse]:
    return service.list_grupos_ot(db, activo_id=activo_id)


@plan_maestro_router.get(
    "/{tarea_id}",
    response_model=PlanMaestroTareaResponse,
    summary="Obtener detalle de una tarea del Plan Maestro por ID",
)
def get_plan_maestro_tarea(
    tarea_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> Any:
    return service.get_plan_maestro_or_404(db, tarea_id)


@plan_maestro_router.post(
    "",
    response_model=PlanMaestroTareaResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear nueva tarea en el Plan Maestro (ADMIN / SUPERADMIN)",
)
def create_plan_maestro_tarea(
    payload: PlanMaestroTareaCreate,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    return service.create_plan_maestro_tarea(db, payload)


@plan_maestro_router.patch(
    "/{tarea_id}",
    response_model=PlanMaestroTareaResponse,
    summary="Actualizar frecuencia, tiempos o datos de una tarea del Plan Maestro (ADMIN / SUPERADMIN)",
)
def update_plan_maestro_tarea(
    tarea_id: int,
    payload: PlanMaestroTareaUpdate,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Any:
    return service.update_plan_maestro_tarea(db, tarea_id, payload)


@plan_maestro_router.delete(
    "/{tarea_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar tarea del Plan Maestro sin historial asociado (ADMIN / SUPERADMIN)",
)
def delete_plan_maestro_tarea(
    tarea_id: int,
    _current_user: AdminOrSuperDep,
    db: DbDep,
) -> Response:
    service.delete_plan_maestro_tarea(db, tarea_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
