from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.storage import storage_service
from app.modules.bitacora.models import BitacoraEvidencia, BitacoraMantenimiento, PrioridadTarea
from app.modules.ordenes_trabajo import service as ot_service
from app.modules.planificacion import service as planificacion_service
from app.modules.planificacion.models import EstadoTarea
from app.modules.reportes import excel_builder, pdf_builder


def _safe_download_evidence(object_key: str) -> bytes | None:
    try:
        return storage_service.download_bytes(object_key)
    except Exception:
        return None


# =========================================================
# 1. EXPORTACIÓN PLANIFICACIÓN SEMANAL (RM-PSM-01)
# =========================================================
def export_planificacion_semanal(
    db: Session,
    anio: int,
    numero_semana: int,
    formato: str,
) -> tuple[bytes, str]:
    semana = planificacion_service.get_semana_por_anio_numero_or_404(
        db,
        anio=anio,
        numero_semana=numero_semana,
    )
    base_name = f"RM-PSM-01_{semana.anio}_Semana_{semana.numero_semana:02d}"
    if formato == "pdf":
        return pdf_builder.build_planificacion_pdf(semana), f"{base_name}.pdf"
    return excel_builder.build_planificacion_excel(semana), f"{base_name}.xlsx"


def export_planificacion_por_id(
    db: Session,
    planificacion_id: int,
    formato: str,
) -> tuple[bytes, str]:
    semana = planificacion_service.get_semana_detalle_or_404(db, planificacion_id)
    base_name = f"RM-PSM-01_{semana.anio}_Semana_{semana.numero_semana:02d}"
    if formato == "pdf":
        return pdf_builder.build_planificacion_pdf(semana), f"{base_name}.pdf"
    return excel_builder.build_planificacion_excel(semana), f"{base_name}.xlsx"


# =========================================================
# 2. EXPORTACIÓN ORDEN DE TRABAJO (RM-OTC-01)
# =========================================================
def export_orden_trabajo(
    db: Session,
    ot_id: int,
    formato: str,
) -> tuple[bytes, str]:
    ot = ot_service.get_ot_or_404(db, ot_id)
    evidencias_bytes: dict[int, bytes | None] = {
        ev.id: _safe_download_evidence(ev.foto_url) for ev in (ot.evidencias or [])
    }

    base_name = f"RM-OTC-01_{ot.codigo_ot}"
    if formato == "pdf":
        return pdf_builder.build_ot_pdf(ot, evidencias_bytes), f"{base_name}.pdf"
    return excel_builder.build_ot_excel(ot, evidencias_bytes), f"{base_name}.xlsx"


# =========================================================
# 3. EXPORTACIÓN BITÁCORA DE MANTENIMIENTO (RM-BTM-01)
# =========================================================
def export_bitacora(
    db: Session,
    formato: str,
    anio: int | None = None,
    numero_semana: int | None = None,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    activo_id: int | None = None,
    prioridad: PrioridadTarea | None = None,
    estado: EstadoTarea | None = None,
    incluir_evidencias: bool = True,
) -> tuple[bytes, str]:
    filters = []
    desc_parts: list[str] = []

    if anio is not None:
        filters.append(BitacoraMantenimiento.anio == anio)
        desc_parts.append(f"Año {anio}")
    if numero_semana is not None:
        filters.append(BitacoraMantenimiento.numero_semana == numero_semana)
        desc_parts.append(f"Semana {numero_semana:02d}")
    if fecha_desde is not None:
        filters.append(BitacoraMantenimiento.fecha_inicio >= fecha_desde)
        desc_parts.append(f"Desde {fecha_desde.isoformat()}")
    if fecha_hasta is not None:
        filters.append(BitacoraMantenimiento.fecha_inicio <= fecha_hasta)
        desc_parts.append(f"Hasta {fecha_hasta.isoformat()}")
    if activo_id is not None:
        filters.append(BitacoraMantenimiento.activo_id == activo_id)
        desc_parts.append(f"Activo ID {activo_id}")
    if prioridad is not None:
        filters.append(BitacoraMantenimiento.prioridad == prioridad)
        desc_parts.append(f"Prioridad {prioridad.value}")
    if estado is not None:
        filters.append(BitacoraMantenimiento.estado == estado)
        desc_parts.append(f"Estado {estado.value}")

    filtros_descripcion = " | ".join(desc_parts) if desc_parts else "Todos los registros"

    stmt = (
        select(BitacoraMantenimiento)
        .options(
            joinedload(BitacoraMantenimiento.activo),
            joinedload(BitacoraMantenimiento.orden_trabajo),
            joinedload(BitacoraMantenimiento.registrado_por),
            selectinload(BitacoraMantenimiento.responsables),
            selectinload(BitacoraMantenimiento.evidencias).options(
                joinedload(BitacoraEvidencia.subido_por)
            ),
        )
        .where(*filters)
        .order_by(BitacoraMantenimiento.fecha_inicio.asc(), BitacoraMantenimiento.id.asc())
    )
    registros = list(db.scalars(stmt).all())

    evidencias_bytes: dict[int, bytes | None] = {}
    if incluir_evidencias:
        for reg in registros:
            for ev in (reg.evidencias or []):
                evidencias_bytes[ev.id] = _safe_download_evidence(ev.foto_url)

    suffix_parts = ["RM-BTM-01_Bitacora"]
    if anio is not None:
        suffix_parts.append(str(anio))
    if numero_semana is not None:
        suffix_parts.append(f"S{numero_semana:02d}")
    base_name = "_".join(suffix_parts)

    if formato == "pdf":
        return (
            pdf_builder.build_bitacora_pdf(registros, filtros_descripcion, evidencias_bytes),
            f"{base_name}.pdf",
        )
    return (
        excel_builder.build_bitacora_excel(registros, filtros_descripcion, evidencias_bytes),
        f"{base_name}.xlsx",
    )
