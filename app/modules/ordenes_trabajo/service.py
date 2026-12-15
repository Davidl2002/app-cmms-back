from datetime import date, datetime, timezone
import io
import math
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, not_, or_, select, text
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.storage import storage_service
from app.modules.activos.models import Activo, PlanMaestroTarea, TipoMantenimiento
from app.modules.activos.service import INVALID_GRUPO_OT_VALUES
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.ordenes_trabajo.models import EstadoOT, OrdenTrabajo, OTEvidencia, OTTareaChecklist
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
from app.modules.planificacion.models import EstadoTarea, PlanificacionTarea
from app.modules.planificacion.schemas import ResponsableResumenResponse
from app.modules.planificacion.service import WsNotification

ALLOWED_IMAGE_CONTENT_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/heic",
    "image/heif",
    "image/gif",
}
MAX_EVIDENCE_BYTES = 15 * 1024 * 1024  # 15 MB


def _ot_detail_options() -> tuple[Any, ...]:
    return (
        joinedload(OrdenTrabajo.activo),
        joinedload(OrdenTrabajo.realizado_por),
        joinedload(OrdenTrabajo.aprobado_por),
        joinedload(OrdenTrabajo.verificado_por),
        selectinload(OrdenTrabajo.checklist_items).options(
            joinedload(OTTareaChecklist.plan_maestro),
            joinedload(OTTareaChecklist.completada_por),
        ),
        selectinload(OrdenTrabajo.evidencias).options(
            joinedload(OTEvidencia.subido_por),
        ),
    )


def _clean_grupo_ot(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().upper()
    if not cleaned or cleaned in ("NAN", "NONE", "NULL"):
        return None
    return cleaned


def serialize_evidencia(evidencia: OTEvidencia) -> OTEvidenciaResponse:
    """Convierte la clave relativa guardada en PostgreSQL en una URL firmada temporal de MinIO."""
    signed_url = storage_service.generate_presigned_url(evidencia.foto_url)
    return OTEvidenciaResponse(
        id=evidencia.id,
        ot_id=evidencia.ot_id,
        observacion=evidencia.observacion,
        area_equipo_detalle=evidencia.area_equipo_detalle,
        foto_key=evidencia.foto_url,
        foto_url=signed_url,
        subido_por_id=evidencia.subido_por_id,
        created_at=evidencia.created_at,
        subido_por=(
            ResponsableResumenResponse.model_validate(evidencia.subido_por)
            if evidencia.subido_por
            else None
        ),
    )


def serialize_ot_detalle(ot: OrdenTrabajo) -> OrdenTrabajoDetalleResponse:
    return OrdenTrabajoDetalleResponse(
        id=ot.id,
        codigo_ot=ot.codigo_ot,
        planificacion_tarea_id=ot.planificacion_tarea_id,
        activo_id=ot.activo_id,
        area_zona=ot.area_zona,
        codigo_interno_equipo=ot.codigo_interno_equipo,
        unidad_ref=ot.unidad_ref,
        cantidad_unidades=ot.cantidad_unidades,
        tipo_mantenimiento=ot.tipo_mantenimiento,
        fecha_emision=ot.fecha_emision,
        fecha_inicio=ot.fecha_inicio,
        fecha_fin=ot.fecha_fin,
        tiempo_real_min=ot.tiempo_real_min,
        reporte_trabajo=ot.reporte_trabajo,
        observaciones_mtto=ot.observaciones_mtto,
        observaciones_produccion=ot.observaciones_produccion,
        estado=ot.estado,
        realizado_por_id=ot.realizado_por_id,
        aprobado_por_id=ot.aprobado_por_id,
        aprobado_at=ot.aprobado_at,
        verificado_por_id=ot.verificado_por_id,
        verificado_at=ot.verificado_at,
        created_at=ot.created_at,
        updated_at=ot.updated_at,
        activo=ot.activo,
        realizado_por=ot.realizado_por,
        aprobado_por=ot.aprobado_por,
        verificado_por=ot.verificado_por,
        checklist_items=[
            OTChecklistItemResponse.model_validate(item) for item in ot.checklist_items
        ],
        evidencias=[serialize_evidencia(ev) for ev in ot.evidencias],
    )


def _build_ot_ws_payload(
    event: str,
    ot: OrdenTrabajo,
    actor: Usuario,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "ot_id": ot.id,
        "codigo_ot": ot.codigo_ot,
        "estado": ot.estado.value if isinstance(ot.estado, EstadoOT) else str(ot.estado),
        "tipo_mantenimiento": (
            ot.tipo_mantenimiento.value
            if isinstance(ot.tipo_mantenimiento, TipoMantenimiento)
            else str(ot.tipo_mantenimiento)
        ),
        "activo_id": ot.activo_id,
        "codigo_interno_equipo": ot.codigo_interno_equipo,
        "activo_nombre": ot.activo.nombre if ot.activo else None,
        "area_zona": ot.area_zona,
        "realizado_por_id": ot.realizado_por_id,
        "aprobado_por_id": ot.aprobado_por_id,
        "verificado_por_id": ot.verificado_por_id,
        "actor": {
            "id": actor.id,
            "nombre_completo": actor.nombre_completo,
            "rol": actor.rol.value if isinstance(actor.rol, RolUsuario) else str(actor.rol),
        },
    }
    if extra:
        data.update(extra)
    return {
        "event": event,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": data,
    }


def _generate_next_codigo_ot(db: Session, anio: int) -> str:
    """Genera correlativo anual OT-YYYY-NNNN protegido con advisory lock transaccional."""
    lock_key = 400_000 + anio
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})

    prefix = f"OT-{anio}-"
    stmt = (
        select(OrdenTrabajo.codigo_ot)
        .where(OrdenTrabajo.codigo_ot.like(f"{prefix}%"))
        .order_by(func.length(OrdenTrabajo.codigo_ot).desc(), OrdenTrabajo.codigo_ot.desc())
        .limit(1)
    )
    last_code = db.scalar(stmt)
    next_num = 1
    if last_code and last_code.startswith(prefix):
        suffix = last_code[len(prefix) :]
        if suffix.isdigit():
            next_num = int(suffix) + 1
    return f"{prefix}{next_num:04d}"


def _ensure_ot_editable(ot: OrdenTrabajo) -> None:
    if ot.estado == EstadoOT.CERRADA:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"La Orden de Trabajo '{ot.codigo_ot}' ya se encuentra CERRADA y no admite modificaciones.",
        )


def _check_field_actor_permission(db: Session, ot: OrdenTrabajo, actor: Usuario) -> None:
    """Permite acciones operativas a ADMIN/SUPERADMIN o al técnico responsable/asignado."""
    if actor.rol in (RolUsuario.SUPERADMIN, RolUsuario.ADMIN):
        return
    if actor.rol != RolUsuario.TECNICO:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo técnicos o jefatura de mantenimiento pueden ejecutar trabajo en una OT.",
        )
    if ot.realizado_por_id is not None and ot.realizado_por_id != actor.id:
        # Si viene de una tarea planificada con múltiples técnicos N:M, permitir a los co-responsables
        if ot.planificacion_tarea_id is not None:
            plan_tarea = db.scalar(
                select(PlanificacionTarea)
                .options(selectinload(PlanificacionTarea.responsables))
                .where(PlanificacionTarea.id == ot.planificacion_tarea_id)
            )
            if plan_tarea and any(u.id == actor.id for u in plan_tarea.responsables):
                return
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Esta Orden de Trabajo está asignada a otro técnico responsable.",
        )


# =========================================================
# CONSULTAS Y CREACIÓN DE OT
# =========================================================
def get_ot_or_404(db: Session, ot_id: int) -> OrdenTrabajo:
    stmt = select(OrdenTrabajo).options(*_ot_detail_options()).where(OrdenTrabajo.id == ot_id)
    ot = db.scalar(stmt)
    if ot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Orden de Trabajo con id {ot_id} no encontrada.",
        )
    return ot


def list_ordenes_trabajo(
    db: Session,
    page: int = 1,
    page_size: int = 20,
    estado: EstadoOT | None = None,
    tipo_mantenimiento: TipoMantenimiento | None = None,
    activo_id: int | None = None,
    realizado_por_id: int | None = None,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    pendiente_firma: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    filters = []
    if estado is not None:
        filters.append(OrdenTrabajo.estado == estado)
    if tipo_mantenimiento is not None:
        filters.append(OrdenTrabajo.tipo_mantenimiento == tipo_mantenimiento)
    if activo_id is not None:
        filters.append(OrdenTrabajo.activo_id == activo_id)
    if realizado_por_id is not None:
        filters.append(OrdenTrabajo.realizado_por_id == realizado_por_id)
    if fecha_desde is not None:
        filters.append(OrdenTrabajo.fecha_emision >= fecha_desde)
    if fecha_hasta is not None:
        filters.append(OrdenTrabajo.fecha_emision <= fecha_hasta)
    if pendiente_firma:
        pf = pendiente_firma.strip().upper()
        if pf == "ADMIN":
            filters.append(OrdenTrabajo.estado == EstadoOT.PENDIENTE_APROBACION)
            filters.append(OrdenTrabajo.aprobado_por_id.is_(None))
        elif pf == "VERIFICADOR":
            filters.append(OrdenTrabajo.estado == EstadoOT.PENDIENTE_APROBACION)
            filters.append(OrdenTrabajo.aprobado_por_id.is_not(None))
            filters.append(OrdenTrabajo.verificado_por_id.is_(None))
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                OrdenTrabajo.codigo_ot.ilike(pattern),
                OrdenTrabajo.codigo_interno_equipo.ilike(pattern),
                OrdenTrabajo.area_zona.ilike(pattern),
                OrdenTrabajo.reporte_trabajo.ilike(pattern),
            )
        )

    count_stmt = select(func.count()).select_from(OrdenTrabajo).where(*filters)
    total = int(db.scalar(count_stmt) or 0)
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    offset = (page - 1) * page_size

    stmt = (
        select(OrdenTrabajo)
        .options(
            joinedload(OrdenTrabajo.activo),
            joinedload(OrdenTrabajo.realizado_por),
            joinedload(OrdenTrabajo.aprobado_por),
            joinedload(OrdenTrabajo.verificado_por),
        )
        .where(*filters)
        .order_by(OrdenTrabajo.id.desc())
        .offset(offset)
        .limit(page_size)
    )
    ots = list(db.scalars(stmt).all())

    ot_ids = [o.id for o in ots]
    chk_map: dict[int, tuple[int, int]] = {}
    ev_map: dict[int, int] = {}
    if ot_ids:
        chk_rows = db.execute(
            select(
                OTTareaChecklist.ot_id,
                func.count(OTTareaChecklist.id).label("total"),
                func.count(OTTareaChecklist.id)
                .filter(OTTareaChecklist.completada.is_(True))
                .label("done"),
            )
            .where(OTTareaChecklist.ot_id.in_(ot_ids))
            .group_by(OTTareaChecklist.ot_id)
        ).all()
        for r in chk_rows:
            chk_map[r.ot_id] = (int(r.total), int(r.done))

        ev_rows = db.execute(
            select(OTEvidencia.ot_id, func.count(OTEvidencia.id).label("total"))
            .where(OTEvidencia.ot_id.in_(ot_ids))
            .group_by(OTEvidencia.ot_id)
        ).all()
        for r in ev_rows:
            ev_map[r.ot_id] = int(r.total)

    items = [
        OrdenTrabajoResumenResponse(
            id=o.id,
            codigo_ot=o.codigo_ot,
            planificacion_tarea_id=o.planificacion_tarea_id,
            activo_id=o.activo_id,
            area_zona=o.area_zona,
            codigo_interno_equipo=o.codigo_interno_equipo,
            unidad_ref=o.unidad_ref,
            cantidad_unidades=o.cantidad_unidades,
            tipo_mantenimiento=o.tipo_mantenimiento,
            fecha_emision=o.fecha_emision,
            fecha_inicio=o.fecha_inicio,
            fecha_fin=o.fecha_fin,
            tiempo_real_min=o.tiempo_real_min,
            estado=o.estado,
            realizado_por_id=o.realizado_por_id,
            aprobado_por_id=o.aprobado_por_id,
            aprobado_at=o.aprobado_at,
            verificado_por_id=o.verificado_por_id,
            verificado_at=o.verificado_at,
            created_at=o.created_at,
            updated_at=o.updated_at,
            activo=o.activo,
            realizado_por=o.realizado_por,
            aprobado_por=o.aprobado_por,
            verificado_por=o.verificado_por,
            total_checklist=chk_map.get(o.id, (0, 0))[0],
            checklist_completadas=chk_map.get(o.id, (0, 0))[1],
            total_evidencias=ev_map.get(o.id, 0),
        )
        for o in ots
    ]

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


def create_orden_trabajo(
    db: Session,
    data: OrdenTrabajoCreate,
    actor: Usuario,
    commit: bool = True,
) -> tuple[OrdenTrabajo, list[WsNotification]]:
    """Crea una OT correlativa desde una tarea planificada o directa y puebla su checklist."""
    if actor.rol == RolUsuario.VERIFICADOR:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El rol VERIFICADOR solo está autorizado para revisión y firma de cierre.",
        )

    activo_id = data.activo_id
    plan_maestro_id = data.plan_maestro_id
    resolved_grupo_ot = _clean_grupo_ot(data.grupo_ot)
    area_zona = data.area_zona
    codigo_interno_equipo = data.codigo_interno_equipo
    unidad_ref = data.unidad_ref
    cantidad_unidades = data.cantidad_unidades
    tipo_mtto = data.tipo_mantenimiento
    realizado_por_id = data.realizado_por_id
    fallback_checklist_desc: str | None = None

    # 1. Hidratar desde PlanificacionTarea si se proporcionó
    plan_tarea: PlanificacionTarea | None = None
    if data.planificacion_tarea_id is not None:
        plan_tarea = db.scalar(
            select(PlanificacionTarea)
            .options(
                joinedload(PlanificacionTarea.activo).joinedload(Activo.ubicacion),
                joinedload(PlanificacionTarea.plan_maestro),
                selectinload(PlanificacionTarea.responsables),
            )
            .where(PlanificacionTarea.id == data.planificacion_tarea_id)
        )
        if plan_tarea is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Tarea planificada con id {data.planificacion_tarea_id} no encontrada.",
            )
        if actor.rol == RolUsuario.TECNICO and not any(
            u.id == actor.id for u in plan_tarea.responsables
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Solo puedes generar una OT de tareas planificadas asignadas a ti.",
            )

        if activo_id is None:
            activo_id = plan_tarea.activo_id
        if plan_maestro_id is None:
            plan_maestro_id = plan_tarea.plan_maestro_id
        if area_zona is None and plan_tarea.area_equipo_texto:
            area_zona = plan_tarea.area_equipo_texto
        if unidad_ref is None:
            unidad_ref = plan_tarea.unidad_ref
        if cantidad_unidades is None:
            cantidad_unidades = plan_tarea.cantidad_unidades
        if realizado_por_id is None:
            if actor.rol == RolUsuario.TECNICO:
                realizado_por_id = actor.id
            elif plan_tarea.responsables:
                realizado_por_id = plan_tarea.responsables[0].id
        fallback_checklist_desc = plan_tarea.actividad

    # 2. Hidratar desde PlanMaestroTarea si aplica
    pm_ref: PlanMaestroTarea | None = None
    if plan_maestro_id is not None:
        pm_ref = db.get(PlanMaestroTarea, plan_maestro_id)
        if pm_ref is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Tarea del Plan Maestro con id {plan_maestro_id} no encontrada.",
            )
        if activo_id is None:
            activo_id = pm_ref.activo_id
        if tipo_mtto is None:
            tipo_mtto = pm_ref.tipo_mantenimiento
        if resolved_grupo_ot is None:
            resolved_grupo_ot = _clean_grupo_ot(pm_ref.grupo_ot)
        if fallback_checklist_desc is None:
            fallback_checklist_desc = pm_ref.actividad

    # 3. Validar e hidratar desde Activo
    activo: Activo | None = None
    if activo_id is not None:
        activo = db.scalar(
            select(Activo)
            .options(joinedload(Activo.ubicacion))
            .where(Activo.id == activo_id)
        )
        if activo is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Activo con id {activo_id} no encontrado.",
            )
        if cantidad_unidades is not None and cantidad_unidades > activo.cantidad_total:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"cantidad_unidades ({cantidad_unidades}) supera la cantidad_total "
                    f"({activo.cantidad_total}) del activo '{activo.codigo_activo}'."
                ),
            )
        if codigo_interno_equipo is None:
            codigo_interno_equipo = activo.codigo_activo
        if area_zona is None and activo.ubicacion is not None:
            area_zona = activo.ubicacion.nombre

    # 4. Validar realizado_por_id si se envió
    if realizado_por_id is None and actor.rol == RolUsuario.TECNICO:
        realizado_por_id = actor.id
    if realizado_por_id is not None:
        resp_user = db.get(Usuario, realizado_por_id)
        if resp_user is None or not resp_user.activo:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Usuario responsable con id {realizado_por_id} no encontrado o inactivo.",
            )

    fecha_emision = data.fecha_emision or date.today()
    codigo_ot = _generate_next_codigo_ot(db, fecha_emision.year)

    ot = OrdenTrabajo(
        codigo_ot=codigo_ot,
        planificacion_tarea_id=data.planificacion_tarea_id,
        activo_id=activo_id,
        area_zona=area_zona,
        codigo_interno_equipo=codigo_interno_equipo,
        unidad_ref=unidad_ref,
        cantidad_unidades=cantidad_unidades,
        tipo_mantenimiento=tipo_mtto or TipoMantenimiento.PREVENTIVO,
        fecha_emision=fecha_emision,
        reporte_trabajo=data.reporte_trabajo,
        observaciones_mtto=data.observaciones_mtto,
        observaciones_produccion=data.observaciones_produccion,
        estado=EstadoOT.ABIERTA,
        realizado_por_id=realizado_por_id,
    )
    db.add(ot)
    db.flush()

    # 5. Poblado automático de ot_tareas_checklist por grupo_ot (o tarea individual + manuales)
    added_pm_ids: set[int] = set()
    if resolved_grupo_ot is not None:
        pm_filters = [
            func.upper(PlanMaestroTarea.grupo_ot) == resolved_grupo_ot,
            not_(PlanMaestroTarea.grupo_ot.in_(INVALID_GRUPO_OT_VALUES)),
        ]
        if activo_id is not None:
            pm_filters.append(PlanMaestroTarea.activo_id == activo_id)
        grupo_tasks = list(
            db.scalars(
                select(PlanMaestroTarea)
                .where(*pm_filters)
                .order_by(PlanMaestroTarea.id.asc())
            ).all()
        )
        if not grupo_tasks:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    f"No se encontraron actividades en el Plan Maestro para grupo_ot='{resolved_grupo_ot}'"
                    + (f" y activo_id={activo_id}." if activo_id else ".")
                ),
            )
        for g_task in grupo_tasks:
            db.add(
                OTTareaChecklist(
                    ot_id=ot.id,
                    plan_maestro_id=g_task.id,
                    descripcion_tarea=g_task.actividad,
                )
            )
            added_pm_ids.add(g_task.id)
    elif pm_ref is not None:
        db.add(
            OTTareaChecklist(
                ot_id=ot.id,
                plan_maestro_id=pm_ref.id,
                descripcion_tarea=pm_ref.actividad,
            )
        )
        added_pm_ids.add(pm_ref.id)
    elif fallback_checklist_desc and not data.checklist_items:
        db.add(
            OTTareaChecklist(
                ot_id=ot.id,
                plan_maestro_id=None,
                descripcion_tarea=fallback_checklist_desc,
            )
        )

    for manual_item in data.checklist_items:
        if manual_item.plan_maestro_id and manual_item.plan_maestro_id in added_pm_ids:
            continue
        db.add(
            OTTareaChecklist(
                ot_id=ot.id,
                plan_maestro_id=manual_item.plan_maestro_id,
                descripcion_tarea=manual_item.descripcion_tarea,
                observacion=manual_item.observacion,
            )
        )

    if commit:
        db.commit()
    else:
        db.flush()

    loaded = get_ot_or_404(db, ot.id)
    notifications: list[WsNotification] = []
    if loaded.realizado_por_id and loaded.realizado_por_id != actor.id:
        notifications.append(
            WsNotification(
                target_user_ids=[loaded.realizado_por_id],
                target_role=None,
                payload=_build_ot_ws_payload("ot.asignada", loaded, actor),
            )
        )
    return loaded, notifications


def update_orden_trabajo(
    db: Session,
    ot_id: int,
    data: OrdenTrabajoUpdate,
    actor: Usuario,
) -> OrdenTrabajo:
    ot = get_ot_or_404(db, ot_id)
    _ensure_ot_editable(ot)
    _check_field_actor_permission(db, ot, actor)

    changes = data.model_dump(exclude_unset=True)
    if "realizado_por_id" in changes and changes["realizado_por_id"] is not None:
        if actor.rol not in (RolUsuario.SUPERADMIN, RolUsuario.ADMIN):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Solo ADMIN o SUPERADMIN pueden reasignar el responsable de una OT.",
            )
        resp_user = db.get(Usuario, changes["realizado_por_id"])
        if resp_user is None or not resp_user.activo:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Nuevo técnico responsable no encontrado o inactivo.",
            )

    if "cantidad_unidades" in changes and changes["cantidad_unidades"] is not None and ot.activo:
        if changes["cantidad_unidades"] > ot.activo.cantidad_total:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"cantidad_unidades ({changes['cantidad_unidades']}) supera la cantidad_total "
                    f"({ot.activo.cantidad_total}) del activo."
                ),
            )

    for field, value in changes.items():
        setattr(ot, field, value)

    db.commit()
    return get_ot_or_404(db, ot.id)


# =========================================================
# CHECKLIST OPERATIVO CON AUDITORÍA
# =========================================================
def add_checklist_item(
    db: Session,
    ot_id: int,
    data: OTChecklistItemCreate,
    actor: Usuario,
) -> OTTareaChecklist:
    ot = get_ot_or_404(db, ot_id)
    _ensure_ot_editable(ot)
    _check_field_actor_permission(db, ot, actor)

    if data.plan_maestro_id is not None and db.get(PlanMaestroTarea, data.plan_maestro_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tarea del Plan Maestro con id {data.plan_maestro_id} no encontrada.",
        )

    item = OTTareaChecklist(
        ot_id=ot.id,
        plan_maestro_id=data.plan_maestro_id,
        descripcion_tarea=data.descripcion_tarea,
        observacion=data.observacion,
    )
    db.add(item)
    db.commit()
    return db.scalar(
        select(OTTareaChecklist)
        .options(
            joinedload(OTTareaChecklist.plan_maestro),
            joinedload(OTTareaChecklist.completada_por),
        )
        .where(OTTareaChecklist.id == item.id)
    )


def update_checklist_item(
    db: Session,
    ot_id: int,
    item_id: int,
    data: OTChecklistItemUpdate,
    actor: Usuario,
) -> OTTareaChecklist:
    ot = get_ot_or_404(db, ot_id)
    if ot.estado in (EstadoOT.PENDIENTE_APROBACION, EstadoOT.CERRADA):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No se puede modificar el checklist cuando la OT está en estado {ot.estado.value}.",
        )
    _check_field_actor_permission(db, ot, actor)

    item = db.scalar(
        select(OTTareaChecklist).where(
            OTTareaChecklist.id == item_id,
            OTTareaChecklist.ot_id == ot.id,
        )
    )
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ítem de checklist id={item_id} no encontrado en la OT '{ot.codigo_ot}'.",
        )

    now = datetime.now(timezone.utc)
    if ot.estado == EstadoOT.ABIERTA:
        ot.estado = EstadoOT.EN_PROCESO
        if ot.fecha_inicio is None:
            ot.fecha_inicio = now
        if ot.realizado_por_id is None and actor.rol == RolUsuario.TECNICO:
            ot.realizado_por_id = actor.id

    item.completada = data.completada
    if data.completada:
        item.completada_por_id = actor.id
        item.completada_at = now
    else:
        item.completada_por_id = None
        item.completada_at = None

    if "observacion" in data.model_fields_set:
        item.observacion = data.observacion

    db.commit()
    return db.scalar(
        select(OTTareaChecklist)
        .options(
            joinedload(OTTareaChecklist.plan_maestro),
            joinedload(OTTareaChecklist.completada_por),
        )
        .where(OTTareaChecklist.id == item.id)
    )


# =========================================================
# EVIDENCIAS FOTOGRÁFICAS EN MINIO (S3)
# =========================================================
def upload_ot_evidencia(
    db: Session,
    ot_id: int,
    file_bytes: bytes,
    filename: str,
    content_type: str,
    observacion: str,
    area_equipo_detalle: str | None,
    actor: Usuario,
) -> OTEvidenciaResponse:
    ot = get_ot_or_404(db, ot_id)
    _ensure_ot_editable(ot)
    _check_field_actor_permission(db, ot, actor)

    obs_clean = observacion.strip()
    if len(obs_clean) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="La observación de la evidencia es obligatoria.",
        )

    normalized_ct = (content_type or "").lower().strip()
    if normalized_ct not in ALLOWED_IMAGE_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Tipo de archivo no permitido ('{content_type}'). "
                "Suba una fotografía válida (JPEG, PNG, WEBP o HEIC)."
            ),
        )

    if not file_bytes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="El archivo de imagen está vacío.",
        )
    if len(file_bytes) > MAX_EVIDENCE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="La fotografía supera el límite máximo permitido de 15 MB.",
        )

    object_key = storage_service.upload_file(
        file_obj=io.BytesIO(file_bytes),
        filename=filename,
        prefix="ot",
        content_type=normalized_ct,
    )

    now = datetime.now(timezone.utc)
    if ot.estado == EstadoOT.ABIERTA:
        ot.estado = EstadoOT.EN_PROCESO
        if ot.fecha_inicio is None:
            ot.fecha_inicio = now
        if ot.realizado_por_id is None and actor.rol == RolUsuario.TECNICO:
            ot.realizado_por_id = actor.id

    evidencia = OTEvidencia(
        ot_id=ot.id,
        observacion=obs_clean,
        area_equipo_detalle=area_equipo_detalle.strip() if area_equipo_detalle and area_equipo_detalle.strip() else None,
        foto_url=object_key,
        subido_por_id=actor.id,
    )
    try:
        db.add(evidencia)
        db.commit()
    except Exception:
        db.rollback()
        try:
            storage_service.delete_file(object_key)
        except Exception:
            pass
        raise

    loaded_ev = db.scalar(
        select(OTEvidencia)
        .options(joinedload(OTEvidencia.subido_por))
        .where(OTEvidencia.id == evidencia.id)
    )
    return serialize_evidencia(loaded_ev)


def delete_ot_evidencia(
    db: Session,
    ot_id: int,
    evidencia_id: int,
    actor: Usuario,
) -> None:
    ot = get_ot_or_404(db, ot_id)
    _ensure_ot_editable(ot)
    _check_field_actor_permission(db, ot, actor)

    evidencia = db.scalar(
        select(OTEvidencia).where(
            OTEvidencia.id == evidencia_id,
            OTEvidencia.ot_id == ot.id,
        )
    )
    if evidencia is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Evidencia id={evidencia_id} no encontrada en la OT '{ot.codigo_ot}'.",
        )
    if actor.rol == RolUsuario.TECNICO and evidencia.subido_por_id != actor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo el técnico que subió la fotografía o un administrador puede eliminarla.",
        )

    object_key = evidencia.foto_url
    db.delete(evidencia)
    db.commit()
    try:
        storage_service.delete_file(object_key)
    except Exception:
        pass


# =========================================================
# MÁQUINA DE ESTADOS, FIRMAS DIGITALES Y EVENTOS WEBSOCKET
# =========================================================
def iniciar_ot(
    db: Session,
    ot_id: int,
    actor: Usuario,
) -> OrdenTrabajo:
    ot = get_ot_or_404(db, ot_id)
    if ot.estado != EstadoOT.ABIERTA:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Solo se puede iniciar una OT en estado ABIERTA (estado actual: {ot.estado.value}).",
        )
    _check_field_actor_permission(db, ot, actor)

    ot.estado = EstadoOT.EN_PROCESO
    if ot.fecha_inicio is None:
        ot.fecha_inicio = datetime.now(timezone.utc)
    if ot.realizado_por_id is None:
        ot.realizado_por_id = actor.id

    if ot.planificacion_tarea_id is not None:
        plan_tarea = db.get(PlanificacionTarea, ot.planificacion_tarea_id)
        if plan_tarea and plan_tarea.estado == EstadoTarea.PENDIENTE:
            plan_tarea.estado = EstadoTarea.EN_PROCESO

    db.commit()
    return get_ot_or_404(db, ot.id)


def enviar_ot_a_aprobacion(
    db: Session,
    ot_id: int,
    data: OTEnviarAprobacionRequest,
    actor: Usuario,
) -> tuple[OrdenTrabajo, list[WsNotification]]:
    """Firma del técnico ejecutor -> PENDIENTE_APROBACION + Evento WS a ADMIN."""
    ot = get_ot_or_404(db, ot_id)
    if ot.estado not in (EstadoOT.ABIERTA, EstadoOT.EN_PROCESO):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"La OT '{ot.codigo_ot}' no puede enviarse a aprobación desde el estado {ot.estado.value}."
            ),
        )
    _check_field_actor_permission(db, ot, actor)

    pending_items = [item for item in ot.checklist_items if not item.completada]
    if pending_items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Quedan {len(pending_items)} tarea(s) pendientes por marcar en el checklist "
                "antes de enviar la OT a aprobación."
            ),
        )

    now = datetime.now(timezone.utc)
    if ot.fecha_inicio is None:
        ot.fecha_inicio = now
    ot.fecha_fin = now

    if data.tiempo_real_min is not None:
        ot.tiempo_real_min = data.tiempo_real_min
    elif ot.tiempo_real_min is None:
        elapsed_min = int(round((ot.fecha_fin - ot.fecha_inicio).total_seconds() / 60.0))
        ot.tiempo_real_min = max(1, elapsed_min)

    if data.reporte_trabajo is not None:
        ot.reporte_trabajo = data.reporte_trabajo
    if data.observaciones_mtto is not None:
        ot.observaciones_mtto = data.observaciones_mtto
    if data.observaciones_produccion is not None:
        ot.observaciones_produccion = data.observaciones_produccion

    ot.realizado_por_id = actor.id
    ot.aprobado_por_id = None
    ot.aprobado_at = None
    ot.verificado_por_id = None
    ot.verificado_at = None
    ot.estado = EstadoOT.PENDIENTE_APROBACION

    db.commit()
    updated = get_ot_or_404(db, ot.id)

    notifications = [
        WsNotification(
            target_user_ids=None,
            target_role=RolUsuario.ADMIN.value,
            payload=_build_ot_ws_payload("ot.pendiente_aprobacion", updated, actor),
        )
    ]
    return updated, notifications


def aprobar_ot_jefe_mtto(
    db: Session,
    ot_id: int,
    data: OTAprobarRequest,
    actor: Usuario,
) -> tuple[OrdenTrabajo, list[WsNotification]]:
    """Firma del Jefe de Mantenimiento (ADMIN/SUPERADMIN) -> Notifica a VERIFICADOR."""
    ot = get_ot_or_404(db, ot_id)
    if ot.estado != EstadoOT.PENDIENTE_APROBACION:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"La OT '{ot.codigo_ot}' debe estar en PENDIENTE_APROBACION para ser aprobada "
                f"(estado actual: {ot.estado.value})."
            ),
        )
    if ot.aprobado_por_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"La OT '{ot.codigo_ot}' ya cuenta con firma de aprobación de Mantenimiento.",
        )

    if data.observaciones_mtto is not None:
        ot.observaciones_mtto = data.observaciones_mtto
    ot.aprobado_por_id = actor.id
    ot.aprobado_at = datetime.now(timezone.utc)

    db.commit()
    updated = get_ot_or_404(db, ot.id)

    payload = _build_ot_ws_payload("ot.lista_verificacion", updated, actor)
    notifications = [
        WsNotification(
            target_user_ids=None,
            target_role=RolUsuario.VERIFICADOR.value,
            payload=payload,
        )
    ]
    if updated.realizado_por_id:
        notifications.append(
            WsNotification(
                target_user_ids=[updated.realizado_por_id],
                target_role=None,
                payload=payload,
            )
        )
    return updated, notifications


def verificar_y_cerrar_ot(
    db: Session,
    ot_id: int,
    data: OTVerificarRequest,
    actor: Usuario,
) -> tuple[OrdenTrabajo, list[WsNotification]]:
    """Firma digital de Inocuidad / Calidad (VERIFICADOR/SUPERADMIN) -> CERRADA."""
    ot = get_ot_or_404(db, ot_id)
    if ot.estado != EstadoOT.PENDIENTE_APROBACION:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"La OT '{ot.codigo_ot}' debe estar en PENDIENTE_APROBACION para verificarse "
                f"(estado actual: {ot.estado.value})."
            ),
        )
    if ot.aprobado_por_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "La Orden de Trabajo debe contar primero con la firma de aprobación del "
                "Jefe de Mantenimiento antes del cierre por Inocuidad."
            ),
        )

    if data.observaciones_produccion is not None:
        ot.observaciones_produccion = data.observaciones_produccion
    ot.verificado_por_id = actor.id
    ot.verificado_at = datetime.now(timezone.utc)
    ot.estado = EstadoOT.CERRADA

    if ot.planificacion_tarea_id is not None:
        plan_tarea = db.get(PlanificacionTarea, ot.planificacion_tarea_id)
        if plan_tarea is not None:
            plan_tarea.estado = EstadoTarea.COMPLETADA

    db.commit()
    updated = get_ot_or_404(db, ot.id)

    payload = _build_ot_ws_payload("ot.cerrada", updated, actor)
    notifications = [
        WsNotification(
            target_user_ids=None,
            target_role=RolUsuario.ADMIN.value,
            payload=payload,
        )
    ]
    if updated.realizado_por_id:
        notifications.append(
            WsNotification(
                target_user_ids=[updated.realizado_por_id],
                target_role=None,
                payload=payload,
            )
        )
    return updated, notifications


def rechazar_ot(
    db: Session,
    ot_id: int,
    data: OTRechazarRequest,
    actor: Usuario,
) -> tuple[OrdenTrabajo, list[WsNotification]]:
    """Devuelve una OT en PENDIENTE_APROBACION a EN_PROCESO para correcciones en campo."""
    ot = get_ot_or_404(db, ot_id)
    if ot.estado != EstadoOT.PENDIENTE_APROBACION:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Solo se pueden devolver a ejecución OTs en estado PENDIENTE_APROBACION.",
        )

    prefix = f"[OBSERVACIÓN {actor.rol.value}]: {data.motivo}"
    ot.observaciones_mtto = (
        f"{ot.observaciones_mtto}\n{prefix}" if ot.observaciones_mtto else prefix
    )
    ot.estado = EstadoOT.EN_PROCESO
    ot.aprobado_por_id = None
    ot.aprobado_at = None
    ot.verificado_por_id = None
    ot.verificado_at = None

    db.commit()
    updated = get_ot_or_404(db, ot.id)

    notifications: list[WsNotification] = []
    if updated.realizado_por_id:
        notifications.append(
            WsNotification(
                target_user_ids=[updated.realizado_por_id],
                target_role=None,
                payload=_build_ot_ws_payload(
                    "ot.observada",
                    updated,
                    actor,
                    extra={"motivo": data.motivo},
                ),
            )
        )
    return updated, notifications


def delete_orden_trabajo(db: Session, ot_id: int) -> None:
    ot = get_ot_or_404(db, ot_id)
    if ot.estado == EstadoOT.CERRADA:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No se puede eliminar la OT '{ot.codigo_ot}' porque ya está CERRADA y auditada.",
        )
    keys_to_delete = [ev.foto_url for ev in ot.evidencias]
    db.delete(ot)
    db.commit()
    for key in keys_to_delete:
        try:
            storage_service.delete_file(key)
        except Exception:
            pass

