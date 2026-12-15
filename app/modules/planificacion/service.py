from dataclasses import dataclass
from datetime import date, datetime, timezone
import math
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.modules.activos.models import Activo, PlanMaestroTarea
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.planificacion.models import (
    EstadoTarea,
    PlanificacionSemanal,
    PlanificacionTarea,
    planificacion_tarea_responsables,
)
from app.modules.planificacion.schemas import (
    PlanificacionSemanalCreate,
    PlanificacionSemanalResumenResponse,
    PlanificacionSemanalUpdate,
    PlanificacionTareaCreate,
    PlanificacionTareaUpdate,
    ResponsableResumenResponse,
)


@dataclass
class WsNotification:
    """Mensaje pendiente de despacho por WebSocket tras confirmar la transacción en BD."""

    target_user_ids: list[int] | None
    target_role: str | None
    payload: dict[str, Any]


def _tarea_query_options() -> tuple[Any, ...]:
    return (
        joinedload(PlanificacionTarea.activo),
        joinedload(PlanificacionTarea.plan_maestro),
        joinedload(PlanificacionTarea.planificacion),
        selectinload(PlanificacionTarea.responsables),
    )


def _build_task_ws_payload(
    event: str,
    tarea: PlanificacionTarea,
    actor: Usuario,
) -> dict[str, Any]:
    semana = tarea.planificacion
    activo = tarea.activo
    return {
        "event": event,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": {
            "tarea_id": tarea.id,
            "planificacion_id": tarea.planificacion_id,
            "anio": semana.anio if semana else None,
            "numero_semana": semana.numero_semana if semana else None,
            "fecha_programada": tarea.fecha_programada.isoformat(),
            "actividad": tarea.actividad,
            "estado": tarea.estado.value if isinstance(tarea.estado, EstadoTarea) else str(tarea.estado),
            "activo_id": tarea.activo_id,
            "activo_codigo": activo.codigo_activo if activo else None,
            "activo_nombre": activo.nombre if activo else None,
            "area_equipo_texto": tarea.area_equipo_texto,
            "unidad_ref": tarea.unidad_ref,
            "cantidad_unidades": tarea.cantidad_unidades,
            "apoyo_externo": tarea.apoyo_externo,
            "tiempo_acumulado_seg": tarea.tiempo_acumulado_seg,
            "en_pausa": tarea.en_pausa,
            "responsables": [
                {
                    "id": u.id,
                    "codigo_tecnico": u.codigo_tecnico,
                    "nombre_completo": u.nombre_completo,
                }
                for u in tarea.responsables
            ],
            "actor": {
                "id": actor.id,
                "nombre_completo": actor.nombre_completo,
            },
        },
    }


# =========================================================
# VALIDACIONES INTERNAS
# =========================================================
def _resolve_responsables(db: Session, responsable_ids: list[int]) -> list[Usuario]:
    if not responsable_ids:
        return []

    stmt = select(Usuario).where(Usuario.id.in_(responsable_ids))
    usuarios = list(db.scalars(stmt).all())
    found_map = {u.id: u for u in usuarios}

    missing = [uid for uid in responsable_ids if uid not in found_map]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Usuarios responsables no encontrados: {missing}.",
        )

    for u in usuarios:
        if not u.activo:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"El usuario '{u.nombre_completo}' (id={u.id}) está inactivo y no puede ser asignado.",
            )
        if u.rol not in (RolUsuario.TECNICO, RolUsuario.ADMIN, RolUsuario.SUPERADMIN):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"El usuario '{u.nombre_completo}' tiene rol {u.rol.value} y no puede "
                    "ser asignado como responsable operativo de mantenimiento."
                ),
            )

    return [found_map[uid] for uid in responsable_ids]


def _validate_and_hydrate_task_fields(
    db: Session,
    semana: PlanificacionSemanal,
    plan_maestro_id: int | None,
    activo_id: int | None,
    area_equipo_texto: str | None,
    fecha_programada: date,
    actividad: str | None,
    tiempo_estimado_min: int | None,
    frecuencia: str | None,
    cantidad_unidades: int | None,
) -> dict[str, Any]:
    if fecha_programada < semana.fecha_inicio or fecha_programada > semana.fecha_fin:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"La fecha programada ({fecha_programada}) debe estar dentro del rango "
                f"de la semana {semana.anio}-S{semana.numero_semana:02d} "
                f"({semana.fecha_inicio} a {semana.fecha_fin})."
            ),
        )

    pm: PlanMaestroTarea | None = None
    if plan_maestro_id is not None:
        pm = db.get(PlanMaestroTarea, plan_maestro_id)
        if pm is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Tarea del Plan Maestro con id {plan_maestro_id} no encontrada.",
            )
        if activo_id is None:
            activo_id = pm.activo_id
        elif activo_id != pm.activo_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"El activo_id ({activo_id}) no coincide con el activo ({pm.activo_id}) "
                    f"de la tarea del Plan Maestro '{pm.codigo_tarea}'."
                ),
            )
        if not actividad:
            actividad = pm.actividad
        if tiempo_estimado_min is None:
            tiempo_estimado_min = pm.tiempo_estimado_min if pm.tiempo_estimado_min > 0 else 60
        if not frecuencia:
            frecuencia = pm.frecuencia

    activo: Activo | None = None
    if activo_id is not None:
        activo = db.get(Activo, activo_id)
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

    if activo_id is None and not area_equipo_texto:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="La tarea debe tener un activo_id o un area_equipo_texto.",
        )

    if not actividad or len(actividad.strip()) < 3:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="La descripción de la actividad es obligatoria (mínimo 3 caracteres).",
        )

    return {
        "plan_maestro_id": plan_maestro_id,
        "activo_id": activo_id,
        "area_equipo_texto": area_equipo_texto,
        "fecha_programada": fecha_programada,
        "actividad": actividad.strip(),
        "tiempo_estimado_min": 60 if tiempo_estimado_min is None else tiempo_estimado_min,
        "frecuencia": frecuencia,
        "cantidad_unidades": cantidad_unidades,
    }


# =========================================================
# SEMANAS OPERATIVAS (RM-PSM-01)
# =========================================================
def list_semanas(
    db: Session,
    page: int = 1,
    page_size: int = 20,
    anio: int | None = None,
    numero_semana: int | None = None,
) -> dict[str, Any]:
    filters = []
    if anio is not None:
        filters.append(PlanificacionSemanal.anio == anio)
    if numero_semana is not None:
        filters.append(PlanificacionSemanal.numero_semana == numero_semana)

    count_stmt = select(func.count()).select_from(PlanificacionSemanal).where(*filters)
    total = int(db.scalar(count_stmt) or 0)
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    offset = (page - 1) * page_size

    stmt = (
        select(PlanificacionSemanal)
        .options(joinedload(PlanificacionSemanal.creado_por))
        .where(*filters)
        .order_by(PlanificacionSemanal.anio.desc(), PlanificacionSemanal.numero_semana.desc())
        .offset(offset)
        .limit(page_size)
    )
    semanas = list(db.scalars(stmt).all())

    # Conteos agregados de tareas por semana en una sola consulta
    semana_ids = [s.id for s in semanas]
    stats_map: dict[int, tuple[int, int]] = {}
    if semana_ids:
        stats_stmt = (
            select(
                PlanificacionTarea.planificacion_id,
                func.count(PlanificacionTarea.id).label("total"),
                func.count(PlanificacionTarea.id)
                .filter(PlanificacionTarea.estado == EstadoTarea.COMPLETADA)
                .label("completadas"),
            )
            .where(PlanificacionTarea.planificacion_id.in_(semana_ids))
            .group_by(PlanificacionTarea.planificacion_id)
        )
        for row in db.execute(stats_stmt).all():
            stats_map[row.planificacion_id] = (int(row.total), int(row.completadas))

    items = [
        PlanificacionSemanalResumenResponse(
            id=s.id,
            anio=s.anio,
            numero_semana=s.numero_semana,
            fecha_inicio=s.fecha_inicio,
            fecha_fin=s.fecha_fin,
            creado_por_id=s.creado_por_id,
            observaciones=s.observaciones,
            created_at=s.created_at,
            creado_por=(
                ResponsableResumenResponse.model_validate(s.creado_por)
                if s.creado_por
                else None
            ),
            total_tareas=stats_map.get(s.id, (0, 0))[0],
            tareas_completadas=stats_map.get(s.id, (0, 0))[1],
        )
        for s in semanas
    ]

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


def get_semana_detalle_or_404(db: Session, planificacion_id: int) -> PlanificacionSemanal:
    stmt = (
        select(PlanificacionSemanal)
        .options(
            joinedload(PlanificacionSemanal.creado_por),
            selectinload(PlanificacionSemanal.tareas).options(*_tarea_query_options()),
        )
        .where(PlanificacionSemanal.id == planificacion_id)
    )
    semana = db.scalar(stmt)
    if semana is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Planificación semanal con id {planificacion_id} no encontrada.",
        )
    return semana


def get_semana_por_anio_numero_or_404(
    db: Session,
    anio: int,
    numero_semana: int,
) -> PlanificacionSemanal:
    stmt = (
        select(PlanificacionSemanal)
        .options(
            joinedload(PlanificacionSemanal.creado_por),
            selectinload(PlanificacionSemanal.tareas).options(*_tarea_query_options()),
        )
        .where(
            PlanificacionSemanal.anio == anio,
            PlanificacionSemanal.numero_semana == numero_semana,
        )
    )
    semana = db.scalar(stmt)
    if semana is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No existe planificación registrada para el año {anio}, semana {numero_semana}.",
        )
    return semana


def create_semana(
    db: Session,
    data: PlanificacionSemanalCreate,
    actor: Usuario,
) -> tuple[PlanificacionSemanal, list[WsNotification]]:
    dup_stmt = select(PlanificacionSemanal).where(
        PlanificacionSemanal.anio == data.anio,
        PlanificacionSemanal.numero_semana == data.numero_semana,
    )
    if db.scalar(dup_stmt) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Ya existe una planificación semanal para el año {data.anio}, "
                f"semana {data.numero_semana}."
            ),
        )

    assert data.fecha_inicio is not None and data.fecha_fin is not None
    semana = PlanificacionSemanal(
        anio=data.anio,
        numero_semana=data.numero_semana,
        fecha_inicio=data.fecha_inicio,
        fecha_fin=data.fecha_fin,
        creado_por_id=actor.id,
        observaciones=data.observaciones,
    )
    db.add(semana)
    db.flush()

    created_task_ids: list[int] = []
    for t_data in data.tareas:
        hydrated = _validate_and_hydrate_task_fields(
            db=db,
            semana=semana,
            plan_maestro_id=t_data.plan_maestro_id,
            activo_id=t_data.activo_id,
            area_equipo_texto=t_data.area_equipo_texto,
            fecha_programada=t_data.fecha_programada,
            actividad=t_data.actividad,
            tiempo_estimado_min=t_data.tiempo_estimado_min,
            frecuencia=t_data.frecuencia,
            cantidad_unidades=t_data.cantidad_unidades,
        )
        responsables = _resolve_responsables(db, t_data.responsable_ids)
        nueva_tarea = PlanificacionTarea(
            planificacion_id=semana.id,
            estado=t_data.estado,
            unidad_ref=t_data.unidad_ref,
            apoyo_externo=t_data.apoyo_externo,
            responsables=responsables,
            **hydrated,
        )
        db.add(nueva_tarea)
        db.flush()
        created_task_ids.append(nueva_tarea.id)

    db.commit()
    semana_loaded = get_semana_detalle_or_404(db, semana.id)

    notifications: list[WsNotification] = []
    created_set = set(created_task_ids)
    for tarea in semana_loaded.tareas:
        if tarea.id in created_set and tarea.responsables:
            notifications.append(
                WsNotification(
                    target_user_ids=[u.id for u in tarea.responsables],
                    target_role=None,
                    payload=_build_task_ws_payload("planificacion.tarea_asignada", tarea, actor),
                )
            )

    return semana_loaded, notifications


def update_semana(
    db: Session,
    planificacion_id: int,
    data: PlanificacionSemanalUpdate,
) -> PlanificacionSemanal:
    semana = get_semana_detalle_or_404(db, planificacion_id)
    changes = data.model_dump(exclude_unset=True)

    new_inicio = changes.get("fecha_inicio", semana.fecha_inicio)
    new_fin = changes.get("fecha_fin", semana.fecha_fin)
    if new_fin < new_inicio:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="fecha_fin no puede ser anterior a fecha_inicio.",
        )

    for tarea in semana.tareas:
        if tarea.fecha_programada < new_inicio or tarea.fecha_programada > new_fin:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"No se puede recortar el rango de fechas porque la tarea id={tarea.id} "
                    f"está programada el {tarea.fecha_programada}."
                ),
            )

    for field, value in changes.items():
        setattr(semana, field, value)

    db.commit()
    return get_semana_detalle_or_404(db, semana.id)


def delete_semana(db: Session, planificacion_id: int) -> None:
    semana = db.get(PlanificacionSemanal, planificacion_id)
    if semana is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Planificación semanal con id {planificacion_id} no encontrada.",
        )
    db.delete(semana)
    db.commit()


# =========================================================
# TAREAS DIARIAS Y ASIGNACIÓN N:M
# =========================================================
def get_tarea_or_404(db: Session, tarea_id: int) -> PlanificacionTarea:
    stmt = (
        select(PlanificacionTarea)
        .options(*_tarea_query_options())
        .where(PlanificacionTarea.id == tarea_id)
    )
    tarea = db.scalar(stmt)
    if tarea is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tarea planificada con id {tarea_id} no encontrada.",
        )
    return tarea


def create_tareas_en_semana(
    db: Session,
    planificacion_id: int,
    tareas_data: list[PlanificacionTareaCreate],
    actor: Usuario,
) -> tuple[list[PlanificacionTarea], list[WsNotification]]:
    semana = db.get(PlanificacionSemanal, planificacion_id)
    if semana is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Planificación semanal con id {planificacion_id} no encontrada.",
        )

    created_ids: list[int] = []
    for t_data in tareas_data:
        hydrated = _validate_and_hydrate_task_fields(
            db=db,
            semana=semana,
            plan_maestro_id=t_data.plan_maestro_id,
            activo_id=t_data.activo_id,
            area_equipo_texto=t_data.area_equipo_texto,
            fecha_programada=t_data.fecha_programada,
            actividad=t_data.actividad,
            tiempo_estimado_min=t_data.tiempo_estimado_min,
            frecuencia=t_data.frecuencia,
            cantidad_unidades=t_data.cantidad_unidades,
        )
        responsables = _resolve_responsables(db, t_data.responsable_ids)
        tarea = PlanificacionTarea(
            planificacion_id=semana.id,
            estado=t_data.estado,
            unidad_ref=t_data.unidad_ref,
            apoyo_externo=t_data.apoyo_externo,
            responsables=responsables,
            **hydrated,
        )
        db.add(tarea)
        db.flush()
        created_ids.append(tarea.id)

    db.commit()

    stmt = (
        select(PlanificacionTarea)
        .options(*_tarea_query_options())
        .where(PlanificacionTarea.id.in_(created_ids))
        .order_by(PlanificacionTarea.id.asc())
    )
    loaded_tareas = list(db.scalars(stmt).all())

    notifications: list[WsNotification] = []
    for tarea in loaded_tareas:
        if tarea.responsables:
            notifications.append(
                WsNotification(
                    target_user_ids=[u.id for u in tarea.responsables],
                    target_role=None,
                    payload=_build_task_ws_payload("planificacion.tarea_asignada", tarea, actor),
                )
            )

    return loaded_tareas, notifications


def list_tareas(
    db: Session,
    planificacion_id: int | None = None,
    anio: int | None = None,
    numero_semana: int | None = None,
    fecha: date | None = None,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    responsable_id: int | None = None,
    activo_id: int | None = None,
    estado: EstadoTarea | None = None,
) -> list[PlanificacionTarea]:
    stmt = (
        select(PlanificacionTarea)
        .join(PlanificacionTarea.planificacion)
        .options(*_tarea_query_options())
    )

    if planificacion_id is not None:
        stmt = stmt.where(PlanificacionTarea.planificacion_id == planificacion_id)
    if anio is not None:
        stmt = stmt.where(PlanificacionSemanal.anio == anio)
    if numero_semana is not None:
        stmt = stmt.where(PlanificacionSemanal.numero_semana == numero_semana)
    if fecha is not None:
        stmt = stmt.where(PlanificacionTarea.fecha_programada == fecha)
    if fecha_desde is not None:
        stmt = stmt.where(PlanificacionTarea.fecha_programada >= fecha_desde)
    if fecha_hasta is not None:
        stmt = stmt.where(PlanificacionTarea.fecha_programada <= fecha_hasta)
    if activo_id is not None:
        stmt = stmt.where(PlanificacionTarea.activo_id == activo_id)
    if estado is not None:
        stmt = stmt.where(PlanificacionTarea.estado == estado)
    if responsable_id is not None:
        stmt = stmt.where(
            PlanificacionTarea.id.in_(
                select(planificacion_tarea_responsables.c.planificacion_tarea_id).where(
                    planificacion_tarea_responsables.c.usuario_id == responsable_id
                )
            )
        )

    stmt = stmt.order_by(
        PlanificacionTarea.fecha_programada.asc(),
        PlanificacionTarea.id.asc(),
    )
    return list(db.scalars(stmt).all())


def update_tarea(
    db: Session,
    tarea_id: int,
    data: PlanificacionTareaUpdate,
    actor: Usuario,
) -> tuple[PlanificacionTarea, list[WsNotification]]:
    tarea = get_tarea_or_404(db, tarea_id)
    semana = tarea.planificacion
    changes = data.model_dump(exclude_unset=True)

    old_responsable_ids = {u.id for u in tarea.responsables}

    new_pm_id = changes.get("plan_maestro_id", tarea.plan_maestro_id)
    new_activo_id = changes.get("activo_id", tarea.activo_id)
    new_area_texto = changes.get("area_equipo_texto", tarea.area_equipo_texto)
    new_fecha = changes.get("fecha_programada", tarea.fecha_programada)
    new_actividad = changes.get("actividad", tarea.actividad)
    new_tiempo = changes.get("tiempo_estimado_min", tarea.tiempo_estimado_min)
    new_frecuencia = changes.get("frecuencia", tarea.frecuencia)
    new_cantidad = changes.get("cantidad_unidades", tarea.cantidad_unidades)

    hydrated = _validate_and_hydrate_task_fields(
        db=db,
        semana=semana,
        plan_maestro_id=new_pm_id,
        activo_id=new_activo_id,
        area_equipo_texto=new_area_texto,
        fecha_programada=new_fecha,
        actividad=new_actividad,
        tiempo_estimado_min=new_tiempo,
        frecuencia=new_frecuencia,
        cantidad_unidades=new_cantidad,
    )

    for field, value in hydrated.items():
        setattr(tarea, field, value)

    for extra_field in ("estado", "unidad_ref", "apoyo_externo"):
        if extra_field in changes:
            setattr(tarea, extra_field, changes[extra_field])

    if "responsable_ids" in changes and changes["responsable_ids"] is not None:
        tarea.responsables = _resolve_responsables(db, changes["responsable_ids"])

    db.commit()
    updated = get_tarea_or_404(db, tarea.id)
    new_responsable_ids = {u.id for u in updated.responsables}

    added_ids = sorted(new_responsable_ids - old_responsable_ids)
    kept_ids = sorted(new_responsable_ids & old_responsable_ids)
    removed_ids = sorted(old_responsable_ids - new_responsable_ids)

    notifications: list[WsNotification] = []
    if added_ids:
        notifications.append(
            WsNotification(
                target_user_ids=added_ids,
                target_role=None,
                payload=_build_task_ws_payload("planificacion.tarea_asignada", updated, actor),
            )
        )
    if kept_ids:
        notifications.append(
            WsNotification(
                target_user_ids=kept_ids,
                target_role=None,
                payload=_build_task_ws_payload("planificacion.tarea_actualizada", updated, actor),
            )
        )
    if removed_ids:
        notifications.append(
            WsNotification(
                target_user_ids=removed_ids,
                target_role=None,
                payload=_build_task_ws_payload("planificacion.tarea_desasignada", updated, actor),
            )
        )

    return updated, notifications


def _check_task_actor_permission(tarea: PlanificacionTarea, actor: Usuario) -> set[int]:
    assigned_ids = {u.id for u in tarea.responsables}
    is_admin = actor.rol in (RolUsuario.SUPERADMIN, RolUsuario.ADMIN)
    if not is_admin and actor.id not in assigned_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo los técnicos asignados a esta tarea o el Jefe de Mantenimiento pueden operarla.",
        )
    return assigned_ids


def _close_active_segment(tarea: PlanificacionTarea, now: datetime) -> None:
    if not tarea.en_pausa and tarea.inicio_tramo_at is not None:
        start = tarea.inicio_tramo_at
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        elapsed = max(0, int((now - start).total_seconds()))
        tarea.tiempo_acumulado_seg = (tarea.tiempo_acumulado_seg or 0) + elapsed
    tarea.inicio_tramo_at = None


def _build_task_status_notifications(
    event_name: str,
    updated: PlanificacionTarea,
    actor: Usuario,
    assigned_ids: set[int],
) -> list[WsNotification]:
    payload = _build_task_ws_payload(event_name, updated, actor)
    notifications = [
        WsNotification(
            target_user_ids=None,
            target_role=RolUsuario.ADMIN.value,
            payload=payload,
        )
    ]
    co_assignees = sorted(assigned_ids - {actor.id})
    if co_assignees:
        notifications.append(
            WsNotification(
                target_user_ids=co_assignees,
                target_role=None,
                payload=payload,
            )
        )
    return notifications


def update_tarea_estado(
    db: Session,
    tarea_id: int,
    nuevo_estado: EstadoTarea,
    actor: Usuario,
) -> tuple[PlanificacionTarea, list[WsNotification]]:
    tarea = get_tarea_or_404(db, tarea_id)
    assigned_ids = _check_task_actor_permission(tarea, actor)
    now = datetime.now(timezone.utc)

    if nuevo_estado == EstadoTarea.EN_PROCESO:
        if tarea.estado != EstadoTarea.EN_PROCESO:
            tarea.en_pausa = False
            tarea.inicio_tramo_at = now
    else:
        _close_active_segment(tarea, now)
        tarea.en_pausa = False

    tarea.estado = nuevo_estado
    db.commit()
    updated = get_tarea_or_404(db, tarea.id)
    return updated, _build_task_status_notifications(
        "planificacion.tarea_estado_actualizado",
        updated,
        actor,
        assigned_ids,
    )


def pausar_tarea(
    db: Session,
    tarea_id: int,
    actor: Usuario,
) -> tuple[PlanificacionTarea, list[WsNotification]]:
    """Pausa una tarea EN_PROCESO acumulando los segundos trabajados hasta el momento."""
    tarea = get_tarea_or_404(db, tarea_id)
    assigned_ids = _check_task_actor_permission(tarea, actor)

    if tarea.estado != EstadoTarea.EN_PROCESO:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Solo se puede pausar una tarea que se encuentra EN_PROCESO.",
        )
    if tarea.en_pausa:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="La tarea ya se encuentra en pausa.",
        )

    now = datetime.now(timezone.utc)
    _close_active_segment(tarea, now)
    tarea.en_pausa = True
    db.commit()

    updated = get_tarea_or_404(db, tarea.id)
    return updated, _build_task_status_notifications(
        "planificacion.tarea_pausada",
        updated,
        actor,
        assigned_ids,
    )


def reanudar_tarea(
    db: Session,
    tarea_id: int,
    actor: Usuario,
) -> tuple[PlanificacionTarea, list[WsNotification]]:
    """Reanuda una tarea pausada iniciando un nuevo tramo de tiempo sin perder lo acumulado."""
    tarea = get_tarea_or_404(db, tarea_id)
    assigned_ids = _check_task_actor_permission(tarea, actor)

    if tarea.estado != EstadoTarea.EN_PROCESO or not tarea.en_pausa:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Solo se puede reanudar una tarea EN_PROCESO que esté en pausa.",
        )

    tarea.en_pausa = False
    tarea.inicio_tramo_at = datetime.now(timezone.utc)
    db.commit()

    updated = get_tarea_or_404(db, tarea.id)
    return updated, _build_task_status_notifications(
        "planificacion.tarea_reanudada",
        updated,
        actor,
        assigned_ids,
    )


def delete_tarea(db: Session, tarea_id: int) -> None:
    tarea = db.get(PlanificacionTarea, tarea_id)
    if tarea is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tarea planificada con id {tarea_id} no encontrada.",
        )
    db.delete(tarea)
    db.commit()
