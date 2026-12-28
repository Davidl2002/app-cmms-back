from concurrent.futures import ThreadPoolExecutor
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


def _download_evidences_parallel(evidencias: list[Any]) -> dict[int, bytes | None]:
    if not evidencias:
        return {}
    if len(evidencias) == 1:
        ev = evidencias[0]
        return {ev.id: _safe_download_evidence(ev.foto_url)}
    workers = min(8, len(evidencias))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {ev.id: pool.submit(_safe_download_evidence, ev.foto_url) for ev in evidencias}
        return {ev_id: fut.result() for ev_id, fut in futures.items()}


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
    evidencias_bytes = _download_evidences_parallel(list(ot.evidencias or []))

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

    ots = [ot_service.get_ot_or_404(db, oid) for oid in ot_ids]
    all_evs = [ev for ot in ots for ev in (ot.evidencias or [])]
    all_bytes = _download_evidences_parallel(all_evs)
    bundle: list[tuple[OrdenTrabajo, dict[int, bytes | None]]] = [
        (ot, {ev.id: all_bytes.get(ev.id) for ev in (ot.evidencias or [])})
        for ot in ots
    ]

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


def get_dashboard_kpis(
    db: Session,
    actor: Any,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
) -> dict[str, Any]:
    """Calcula KPIs en tiempo real diferenciados para Jefatura/Verificador y para Técnico."""
    from sqlalchemy import or_
    from sqlalchemy.orm import joinedload, selectinload
    from app.modules.activos.models import Activo, EstadoActivo, TipoMantenimiento
    from app.modules.auth.models import RolUsuario
    from app.modules.bitacora.models import BitacoraMantenimiento, PrioridadTarea, bitacora_responsables
    from app.modules.ordenes_trabajo.models import EstadoOT, OrdenTrabajo
    from app.modules.planificacion.models import (
        EstadoTarea,
        PlanificacionTarea,
        planificacion_tarea_responsables,
    )

    is_tecnico = actor.rol == RolUsuario.TECNICO
    hoy = date.today()

    # 1. Tareas (Planificadas y Manuales)
    t_stmt = select(PlanificacionTarea).options(
        joinedload(PlanificacionTarea.activo),
        selectinload(PlanificacionTarea.evidencias),
    )
    if fecha_desde is not None:
        t_stmt = t_stmt.where(PlanificacionTarea.fecha_programada >= fecha_desde)
    if fecha_hasta is not None:
        t_stmt = t_stmt.where(PlanificacionTarea.fecha_programada <= fecha_hasta)
    if is_tecnico:
        t_stmt = t_stmt.where(
            PlanificacionTarea.id.in_(
                select(planificacion_tarea_responsables.c.planificacion_tarea_id).where(
                    planificacion_tarea_responsables.c.usuario_id == actor.id
                )
            )
        )
    tareas = list(db.scalars(t_stmt).all())

    t_total = len(tareas)
    t_comp = sum(1 for t in tareas if t.estado == EstadoTarea.COMPLETADA)
    t_proc = sum(1 for t in tareas if t.estado == EstadoTarea.EN_PROCESO)
    t_pend = sum(1 for t in tareas if t.estado == EstadoTarea.PENDIENTE)
    t_cumplimiento = round((t_comp / t_total) * 100, 1) if t_total > 0 else 0.0
    horas_reales = round(sum((t.tiempo_acumulado_seg or 0) for t in tareas) / 3600.0, 2)
    horas_estimadas = round(sum((t.tiempo_estimado_min or 0) for t in tareas) / 60.0, 2)

    por_tipo = {k.value: 0 for k in TipoMantenimiento}
    por_prioridad = {k.value: 0 for k in PrioridadTarea}
    for t in tareas:
        tv = t.tipo_mantenimiento.value if hasattr(t.tipo_mantenimiento, "value") else str(t.tipo_mantenimiento)
        pv = t.prioridad.value if hasattr(t.prioridad, "value") else str(t.prioridad)
        por_tipo[tv] = por_tipo.get(tv, 0) + 1
        por_prioridad[pv] = por_prioridad.get(pv, 0) + 1

    # 2. Bitácora
    b_stmt = select(BitacoraMantenimiento)
    if fecha_desde is not None:
        b_stmt = b_stmt.where(BitacoraMantenimiento.fecha_inicio >= fecha_desde)
    if fecha_hasta is not None:
        b_stmt = b_stmt.where(BitacoraMantenimiento.fecha_inicio <= fecha_hasta)
    if is_tecnico:
        b_stmt = b_stmt.where(
            or_(
                BitacoraMantenimiento.registrado_por_id == actor.id,
                BitacoraMantenimiento.id.in_(
                    select(bitacora_responsables.c.bitacora_id).where(
                        bitacora_responsables.c.usuario_id == actor.id
                    )
                ),
            )
        )
    bitacoras = list(db.scalars(b_stmt).all())
    b_total = len(bitacoras)
    b_comp = sum(1 for b in bitacoras if b.estado == EstadoTarea.COMPLETADA)
    b_alta = sum(1 for b in bitacoras if b.prioridad == PrioridadTarea.ALTA)
    b_escaladas = 0 if is_tecnico else sum(1 for b in bitacoras if b.ot_id is not None)

    result: dict[str, Any] = {
        "rol": actor.rol.value if hasattr(actor.rol, "value") else str(actor.rol),
        "fecha_desde": fecha_desde.isoformat() if fecha_desde else None,
        "fecha_hasta": fecha_hasta.isoformat() if fecha_hasta else None,
        "tareas": {
            "total": t_total,
            "completadas": t_comp,
            "en_proceso": t_proc,
            "pendientes": t_pend,
            "cumplimiento_pct": t_cumplimiento,
            "horas_reales": horas_reales,
            "horas_estimadas": horas_estimadas,
            "por_tipo": por_tipo,
            "por_prioridad": por_prioridad,
        },
        "bitacora": {
            "total": b_total,
            "completadas": b_comp,
            "pendientes": b_total - b_comp,
            "prioridad_alta": b_alta,
            "escaladas_ot": b_escaladas,
        },
    }

    if is_tecnico:
        tareas_hoy = [t for t in tareas if t.fecha_programada == hoy]
        activas = sorted(
            [t for t in tareas if t.estado in (EstadoTarea.PENDIENTE, EstadoTarea.EN_PROCESO)],
            key=lambda x: (x.fecha_programada, x.id),
        )[:6]
        result["tecnico"] = {
            "tareas_hoy": len(tareas_hoy),
            "pendientes_hoy": sum(1 for t in tareas_hoy if t.estado != EstadoTarea.COMPLETADA),
            "sin_evidencia": sum(
                1
                for t in tareas
                if t.estado != EstadoTarea.COMPLETADA
                and (not (t.evidencia_observacion or "").strip() or len(t.evidencias or []) == 0)
            ),
            "pendientes_firma": sum(
                1
                for t in tareas
                if (t.primer_responsable_id == actor.id) and not t.firma_tecnico_img
            ),
            "proximas_tareas": [
                {
                    "id": t.id,
                    "fecha_programada": t.fecha_programada.isoformat(),
                    "actividad": t.actividad,
                    "equipo": (
                        f"{t.activo.codigo_activo} · {t.activo.nombre}"
                        if t.activo
                        else (t.area_equipo_texto or "General")
                    ),
                    "estado": t.estado.value if hasattr(t.estado, "value") else str(t.estado),
                    "prioridad": t.prioridad.value if hasattr(t.prioridad, "value") else str(t.prioridad),
                    "tipo_mantenimiento": (
                        t.tipo_mantenimiento.value
                        if hasattr(t.tipo_mantenimiento, "value")
                        else str(t.tipo_mantenimiento)
                    ),
                    "en_pausa": t.en_pausa,
                }
                for t in activas
            ],
        }
        return result

    # 3. Órdenes de Trabajo (solo Jefe / Superadmin / Verificador)
    ot_stmt = select(OrdenTrabajo)
    if fecha_desde is not None:
        ot_stmt = ot_stmt.where(OrdenTrabajo.fecha_emision >= fecha_desde)
    if fecha_hasta is not None:
        ot_stmt = ot_stmt.where(OrdenTrabajo.fecha_emision <= fecha_hasta)
    ots = list(db.scalars(ot_stmt).all())
    ot_total = len(ots)
    ot_abiertas = sum(1 for o in ots if o.estado == EstadoOT.ABIERTA)
    ot_proc = sum(1 for o in ots if o.estado == EstadoOT.EN_PROCESO)
    ot_pend_aprob = sum(1 for o in ots if o.estado == EstadoOT.PENDIENTE_APROBACION)
    ot_cerradas = sum(1 for o in ots if o.estado == EstadoOT.CERRADA)

    # 4. Activos
    activos = list(db.scalars(select(Activo)).all())
    a_total = len(activos)
    a_op = sum(1 for a in activos if a.estado == EstadoActivo.OPERATIVO)
    a_mtto = sum(1 for a in activos if a.estado == EstadoActivo.MANTENIMIENTO)
    a_fuera = sum(1 for a in activos if a.estado == EstadoActivo.FUERA_DE_SERVICIO)

    # 5. Ranking productividad por técnico
    tec_rep = get_reporte_tecnicos(db, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta)
    tec_items = sorted(
        tec_rep.get("items", []),
        key=lambda x: (x.get("tareas_completadas", 0), x.get("horas_trabajadas", 0)),
        reverse=True,
    )

    result["ordenes_trabajo"] = {
        "total": ot_total,
        "abiertas": ot_abiertas,
        "en_proceso": ot_proc,
        "pendientes_aprobacion": ot_pend_aprob,
        "cerradas": ot_cerradas,
        "tasa_cierre_pct": round((ot_cerradas / ot_total) * 100, 1) if ot_total > 0 else 0.0,
    }
    result["activos"] = {
        "total": a_total,
        "operativos": a_op,
        "mantenimiento": a_mtto,
        "fuera_servicio": a_fuera,
        "disponibilidad_pct": round((a_op / a_total) * 100, 1) if a_total > 0 else 0.0,
    }
    result["tecnicos_ranking"] = tec_items[:10]
    return result
