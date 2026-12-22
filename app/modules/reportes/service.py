from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.storage import storage_service
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.bitacora.models import BitacoraEvidencia, BitacoraMantenimiento, PrioridadTarea
from app.modules.ordenes_trabajo import service as ot_service
from app.modules.ordenes_trabajo.models import EstadoOT, OrdenTrabajo
from app.modules.planificacion import service as planificacion_service
from app.modules.planificacion.models import EstadoTarea, PlanificacionTarea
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


def export_ordenes_trabajo_lote(
    db: Session,
    ot_ids: list[int],
    formato: str,
) -> tuple[bytes, str]:
    if not ot_ids:
        raise ValueError("Debe indicar al menos una Orden de Trabajo.")
    if len(ot_ids) == 1:
        return export_orden_trabajo(db, ot_id=ot_ids[0], formato=formato)

    bundle: list[tuple[OrdenTrabajo, dict[int, bytes | None]]] = []
    for oid in ot_ids:
        ot = ot_service.get_ot_or_404(db, oid)
        ev_bytes = {
            ev.id: _safe_download_evidence(ev.foto_url) for ev in (ot.evidencias or [])
        }
        bundle.append((ot, ev_bytes))

    base_name = f"RM-OTC-01_Lote_{len(bundle)}_OTs"
    if formato == "pdf":
        return pdf_builder.build_ot_lote_pdf(bundle), f"{base_name}.pdf"
    return excel_builder.build_ot_lote_excel(bundle), f"{base_name}.xlsx"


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
    ids: str | None = None,
) -> tuple[bytes, str]:
    filters = []
    desc_parts: list[str] = []

    if ids:
        parsed_ids = [int(x.strip()) for x in ids.split(",") if x.strip().isdigit()]
        if parsed_ids:
            filters.append(BitacoraMantenimiento.id.in_(parsed_ids))
            desc_parts.append(f"Selección ({len(parsed_ids)} registros)")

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


# =========================================================
# 4. REPORTE POR TÉCNICOS (HORAS Y TAREAS)
# =========================================================
def get_reporte_tecnicos(
    db: Session,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    tecnico_id: int | None = None,
    tecnico_ids: str | None = None,
) -> dict[str, Any]:
    u_filters = [
        Usuario.activo.is_(True),
        Usuario.rol.in_([RolUsuario.TECNICO, RolUsuario.ADMIN]),
    ]
    parsed_ids: list[int] = []
    if tecnico_ids:
        parsed_ids = [int(x.strip()) for x in tecnico_ids.split(",") if x.strip().isdigit()]
    if tecnico_id is not None and tecnico_id not in parsed_ids:
        parsed_ids.append(tecnico_id)
    if parsed_ids:
        u_filters.append(Usuario.id.in_(parsed_ids))

    usuarios = list(
        db.scalars(
            select(Usuario)
            .where(*u_filters)
            .order_by(Usuario.codigo_tecnico.asc().nulls_last(), Usuario.nombre_completo.asc())
        ).all()
    )

    plan_filters = []
    if fecha_desde is not None:
        plan_filters.append(PlanificacionTarea.fecha_programada >= fecha_desde)
    if fecha_hasta is not None:
        plan_filters.append(PlanificacionTarea.fecha_programada <= fecha_hasta)
    tareas_plan = list(
        db.scalars(
            select(PlanificacionTarea)
            .options(selectinload(PlanificacionTarea.responsables))
            .where(*plan_filters)
        ).all()
    )

    bit_filters = []
    if fecha_desde is not None:
        bit_filters.append(BitacoraMantenimiento.fecha_inicio >= fecha_desde)
    if fecha_hasta is not None:
        bit_filters.append(BitacoraMantenimiento.fecha_inicio <= fecha_hasta)
    registros_bit = list(
        db.scalars(
            select(BitacoraMantenimiento)
            .options(selectinload(BitacoraMantenimiento.responsables))
            .where(*bit_filters)
        ).all()
    )

    ot_filters = []
    if fecha_desde is not None:
        ot_filters.append(OrdenTrabajo.fecha_emision >= fecha_desde)
    if fecha_hasta is not None:
        ot_filters.append(OrdenTrabajo.fecha_emision <= fecha_hasta)
    ots = list(db.scalars(select(OrdenTrabajo).where(*ot_filters)).all())

    rows: list[dict[str, Any]] = []
    for u in usuarios:
        u_plan = [t for t in tareas_plan if any(r.id == u.id for r in (t.responsables or []))]
        plan_comp = sum(1 for t in u_plan if t.estado == EstadoTarea.COMPLETADA)
        plan_proc = sum(1 for t in u_plan if t.estado == EstadoTarea.EN_PROCESO)
        plan_pend = sum(1 for t in u_plan if t.estado == EstadoTarea.PENDIENTE)
        plan_seg = sum(int(t.tiempo_acumulado_seg or 0) for t in u_plan)
        plan_min = round(plan_seg / 60.0, 1) if plan_seg > 0 else float(sum(int(t.tiempo_estimado_min or 0) for t in u_plan if t.estado == EstadoTarea.COMPLETADA))

        u_bit = [b for b in registros_bit if any(r.id == u.id for r in (b.responsables or []))]
        bit_comp = sum(1 for b in u_bit if b.estado == EstadoTarea.COMPLETADA)
        bit_seg = sum(int(b.tiempo_acumulado_seg or 0) for b in u_bit)
        bit_min_manual = sum(int(b.tiempo_empleado_min or 0) for b in u_bit if not b.tiempo_acumulado_seg)
        bit_min = round(bit_seg / 60.0, 1) + float(bit_min_manual)

        u_ots = [o for o in ots if o.realizado_por_id == u.id]
        ot_cerradas = sum(1 for o in u_ots if o.estado == EstadoOT.CERRADA)
        ot_min = float(sum(int(o.tiempo_real_min or 0) for o in u_ots))

        total_tareas = len(u_plan) + len(u_bit) + len(u_ots)
        total_completadas = plan_comp + bit_comp + ot_cerradas
        total_min = round(plan_min + bit_min + ot_min, 1)
        total_horas = round(total_min / 60.0, 2)
        cumplimiento = round((total_completadas / total_tareas) * 100.0, 1) if total_tareas > 0 else 0.0

        rows.append(
            {
                "usuario_id": u.id,
                "codigo_tecnico": u.codigo_tecnico,
                "nombre_completo": u.nombre_completo,
                "rol": u.rol.value if isinstance(u.rol, RolUsuario) else str(u.rol),
                "plan_total": len(u_plan),
                "plan_completadas": plan_comp,
                "plan_en_proceso": plan_proc,
                "plan_pendientes": plan_pend,
                "bitacora_total": len(u_bit),
                "bitacora_completadas": bit_comp,
                "ots_total": len(u_ots),
                "ots_cerradas": ot_cerradas,
                "total_tareas": total_tareas,
                "total_completadas": total_completadas,
                "minutos_plan": round(plan_min, 1),
                "minutos_bitacora": round(bit_min, 1),
                "minutos_ots": round(ot_min, 1),
                "total_minutos": total_min,
                "total_horas": total_horas,
                "cumplimiento_pct": cumplimiento,
            }
        )

    return {
        "fecha_desde": fecha_desde.isoformat() if fecha_desde else None,
        "fecha_hasta": fecha_hasta.isoformat() if fecha_hasta else None,
        "items": rows,
    }


def export_tecnicos_report(
    db: Session,
    formato: str,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    tecnico_id: int | None = None,
    tecnico_ids: str | None = None,
) -> tuple[bytes, str]:
    data = get_reporte_tecnicos(
        db,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        tecnico_id=tecnico_id,
        tecnico_ids=tecnico_ids,
    )
    base_name = "Reporte_Tecnicos_Horas_Tareas"
    if formato == "pdf":
        return pdf_builder.build_tecnicos_pdf(data), f"{base_name}.pdf"
    return excel_builder.build_tecnicos_excel(data), f"{base_name}.xlsx"
