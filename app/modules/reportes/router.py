from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_roles
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.bitacora.models import PrioridadTarea
from app.modules.planificacion.models import EstadoTarea
from app.modules.reportes import service

AuthUserDep = Annotated[Usuario, Depends(get_current_user)]
ReportUserDep = Annotated[
    Usuario,
    Depends(
        require_roles(
            [RolUsuario.SUPERADMIN, RolUsuario.ADMIN, RolUsuario.VERIFICADOR]
        )
    ),
]
DbDep = Annotated[Session, Depends(get_db)]

PDF_MIME = "application/pdf"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

reportes_router = APIRouter(
    prefix="/reportes",
    tags=["Reportes y Exportación Oficial"],
)


def _file_response(file_bytes: bytes, filename: str, media_type: str) -> Response:
    return Response(
        content=file_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


# =========================================================
# 1. PLANIFICACIÓN SEMANAL (RM-PSM-01)
# =========================================================
@reportes_router.get(
    "/planificacion/{anio}/{numero_semana}/pdf",
    summary="Exportar Planificación Semanal (RM-PSM-01) por año y semana en PDF",
)
def download_planificacion_pdf(
    anio: int,
    numero_semana: int,
    _current_user: ReportUserDep,
    db: DbDep,
) -> Response:
    content, filename = service.export_planificacion_semanal(
        db,
        anio=anio,
        numero_semana=numero_semana,
        formato="pdf",
    )
    return _file_response(content, filename, PDF_MIME)


@reportes_router.get(
    "/planificacion/{anio}/{numero_semana}/excel",
    summary="Exportar Planificación Semanal (RM-PSM-01) por año y semana en Excel",
)
def download_planificacion_excel(
    anio: int,
    numero_semana: int,
    _current_user: ReportUserDep,
    db: DbDep,
) -> Response:
    content, filename = service.export_planificacion_semanal(
        db,
        anio=anio,
        numero_semana=numero_semana,
        formato="excel",
    )
    return _file_response(content, filename, XLSX_MIME)



@reportes_router.get(
    "/planificacion/id/{planificacion_id}/pdf",
    summary="Exportar Planificación Semanal (RM-PSM-01) por ID en PDF",
)
def download_planificacion_id_pdf(
    planificacion_id: int,
    _current_user: ReportUserDep,
    db: DbDep,
) -> Response:
    content, filename = service.export_planificacion_por_id(
        db,
        planificacion_id=planificacion_id,
        formato="pdf",
    )
    return _file_response(content, filename, PDF_MIME)


@reportes_router.get(
    "/planificacion/id/{planificacion_id}/excel",
    summary="Exportar Planificación Semanal (RM-PSM-01) por ID en Excel",
)
def download_planificacion_id_excel(
    planificacion_id: int,
    _current_user: ReportUserDep,
    db: DbDep,
) -> Response:
    content, filename = service.export_planificacion_por_id(
        db,
        planificacion_id=planificacion_id,
        formato="excel",
    )
    return _file_response(content, filename, XLSX_MIME)



# =========================================================
# 2. ORDEN DE TRABAJO CON FOTOS Y FIRMAS (RM-OTC-01)
# =========================================================
@reportes_router.get(
    "/ot/lote/pdf",
    summary="Exportar múltiples Órdenes de Trabajo (RM-OTC-01) en un solo PDF",
)
def download_ot_lote_pdf(
    ot_ids: Annotated[str, Query(description="IDs de OTs separados por coma")],
    _current_user: AuthUserDep,
    db: DbDep,
) -> Response:
    parsed = [int(x.strip()) for x in ot_ids.split(",") if x.strip().isdigit()]
    content, filename = service.export_ordenes_trabajo_lote(db, ot_ids=parsed, formato="pdf")
    return _file_response(content, filename, PDF_MIME)


@reportes_router.get(
    "/ot/lote/excel",
    summary="Exportar múltiples Órdenes de Trabajo (RM-OTC-01) en un libro Excel (una pestaña por OT)",
)
def download_ot_lote_excel(
    ot_ids: Annotated[str, Query(description="IDs de OTs separados por coma")],
    _current_user: AuthUserDep,
    db: DbDep,
) -> Response:
    parsed = [int(x.strip()) for x in ot_ids.split(",") if x.strip().isdigit()]
    content, filename = service.export_ordenes_trabajo_lote(db, ot_ids=parsed, formato="excel")
    return _file_response(content, filename, XLSX_MIME)



@reportes_router.get(
    "/ot/{ot_id}/pdf",
    summary="Exportar Orden de Trabajo (RM-OTC-01) en PDF con fotos de MinIO y firmas digitales",
)
def download_ot_pdf(
    ot_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> Response:
    content, filename = service.export_orden_trabajo(db, ot_id=ot_id, formato="pdf")
    return _file_response(content, filename, PDF_MIME)


@reportes_router.get(
    "/ot/{ot_id}/excel",
    summary="Exportar Orden de Trabajo (RM-OTC-01) en Excel con fotos incrustadas y firmas",
)
def download_ot_excel(
    ot_id: int,
    _current_user: AuthUserDep,
    db: DbDep,
) -> Response:
    content, filename = service.export_orden_trabajo(db, ot_id=ot_id, formato="excel")
    return _file_response(content, filename, XLSX_MIME)



# =========================================================
# 3. BITÁCORA DE MANTENIMIENTO (RM-BTM-01)
# =========================================================
@reportes_router.get(
    "/bitacora/pdf",
    summary="Exportar Bitácora de Mantenimiento (RM-BTM-01) en PDF filtrada por fechas, semana o equipo",
)
def download_bitacora_pdf(
    _current_user: AuthUserDep,
    db: DbDep,
    anio: Annotated[int | None, Query(ge=2020, le=2100)] = None,
    numero_semana: Annotated[int | None, Query(ge=1, le=53)] = None,
    fecha_desde: Annotated[date | None, Query()] = None,
    fecha_hasta: Annotated[date | None, Query()] = None,
    activo_id: Annotated[int | None, Query(ge=1)] = None,
    prioridad: Annotated[PrioridadTarea | None, Query()] = None,
    estado: Annotated[EstadoTarea | None, Query()] = None,
    incluir_evidencias: Annotated[
        bool,
        Query(description="Incrustar anexo fotográfico descargado desde MinIO"),
    ] = True,
    ids: Annotated[
        str | None,
        Query(description="IDs separados por coma para exportar solo registros seleccionados"),
    ] = None,
) -> Response:
    content, filename = service.export_bitacora(
        db,
        formato="pdf",
        anio=anio,
        numero_semana=numero_semana,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        activo_id=activo_id,
        prioridad=prioridad,
        estado=estado,
        incluir_evidencias=incluir_evidencias,
        ids=ids,
    )
    return _file_response(content, filename, PDF_MIME)


@reportes_router.get(
    "/bitacora/excel",
    summary="Exportar Bitácora de Mantenimiento (RM-BTM-01) en Excel filtrada por fechas, semana o equipo",
)
def download_bitacora_excel(
    _current_user: AuthUserDep,
    db: DbDep,
    anio: Annotated[int | None, Query(ge=2020, le=2100)] = None,
    numero_semana: Annotated[int | None, Query(ge=1, le=53)] = None,
    fecha_desde: Annotated[date | None, Query()] = None,
    fecha_hasta: Annotated[date | None, Query()] = None,
    activo_id: Annotated[int | None, Query(ge=1)] = None,
    prioridad: Annotated[PrioridadTarea | None, Query()] = None,
    estado: Annotated[EstadoTarea | None, Query()] = None,
    incluir_evidencias: Annotated[
        bool,
        Query(description="Incluir pestaña con fotografías incrustadas desde MinIO"),
    ] = True,
    ids: Annotated[
        str | None,
        Query(description="IDs separados por coma para exportar solo registros seleccionados"),
    ] = None,
) -> Response:
    content, filename = service.export_bitacora(
        db,
        formato="excel",
        anio=anio,
        numero_semana=numero_semana,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        activo_id=activo_id,
        prioridad=prioridad,
        estado=estado,
        incluir_evidencias=incluir_evidencias,
        ids=ids,
    )
    return _file_response(content, filename, XLSX_MIME)



# =========================================================
# 4. REPORTE POR TÉCNICOS (HORAS Y TAREAS)
# =========================================================
@reportes_router.get(
    "/tecnicos",
    summary="Resumen de tareas y horas trabajadas por técnico/responsable",
)
def get_reporte_tecnicos_json(
    _current_user: AuthUserDep,
    db: DbDep,
    fecha_desde: Annotated[date | None, Query()] = None,
    fecha_hasta: Annotated[date | None, Query()] = None,
    tecnico_id: Annotated[int | None, Query(ge=1)] = None,
    tecnico_ids: Annotated[str | None, Query(description="IDs separados por coma")] = None,
) -> dict:
    return service.get_reporte_tecnicos(
        db,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        tecnico_id=tecnico_id,
        tecnico_ids=tecnico_ids,
    )


@reportes_router.get(
    "/tecnicos/pdf",
    summary="Exportar reporte de horas y tareas por técnico en PDF",
)
def download_reporte_tecnicos_pdf(
    _current_user: AuthUserDep,
    db: DbDep,
    fecha_desde: Annotated[date | None, Query()] = None,
    fecha_hasta: Annotated[date | None, Query()] = None,
    tecnico_id: Annotated[int | None, Query(ge=1)] = None,
    tecnico_ids: Annotated[str | None, Query(description="IDs separados por coma")] = None,
) -> Response:
    content, filename = service.export_tecnicos_report(
        db,
        formato="pdf",
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        tecnico_id=tecnico_id,
        tecnico_ids=tecnico_ids,
    )
    return _file_response(content, filename, PDF_MIME)


@reportes_router.get(
    "/tecnicos/excel",
    summary="Exportar reporte de horas y tareas por técnico en Excel",
)
def download_reporte_tecnicos_excel(
    _current_user: AuthUserDep,
    db: DbDep,
    fecha_desde: Annotated[date | None, Query()] = None,
    fecha_hasta: Annotated[date | None, Query()] = None,
    tecnico_id: Annotated[int | None, Query(ge=1)] = None,
    tecnico_ids: Annotated[str | None, Query(description="IDs separados por coma")] = None,
) -> Response:
    content, filename = service.export_tecnicos_report(
        db,
        formato="excel",
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        tecnico_id=tecnico_id,
        tecnico_ids=tecnico_ids,
    )
    return _file_response(content, filename, XLSX_MIME)



@reportes_router.get(
    "/dashboard-kpis",
    summary="Obtener KPIs en tiempo real para el Dashboard (diferenciado por rol)",
)
def get_dashboard_kpis(
    current_user: AuthUserDep,
    db: DbDep,
    fecha_desde: Annotated[date | None, Query()] = None,
    fecha_hasta: Annotated[date | None, Query()] = None,
) -> dict:
    return service.get_dashboard_kpis(
        db,
        actor=current_user,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
    )
