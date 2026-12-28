from dataclasses import dataclass
from datetime import date, datetime, timezone
import math
from typing import Any

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.storage import storage_service
from app.modules.activos.models import Activo, PlanMaestroTarea, TipoMantenimiento
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.planificacion.models import (
    EstadoTarea,
    HorarioTecnico,
    PlanificacionHistorialCambio,
    PlanificacionSemanal,
    PlanificacionTarea,
    PlanificacionTareaEvidencia,
    PrioridadTarea,
    planificacion_tarea_responsables,
)
from app.modules.planificacion.schemas import (
    HorarioTecnicoLoteUpsert,
    MoverTareasSemanaRequest,
    PlanificacionSemanalCreate,
    PlanificacionSemanalResumenResponse,
    PlanificacionSemanalUpdate,
    PlanificacionTareaCreate,
    PlanificacionTareaEvidenciaFotoResponse,
    PlanificacionTareaEvidenciasResponse,
    PlanificacionTareaEvidenciasUpdate,
    PlanificacionTareaManualCreate,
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
        selectinload(PlanificacionTarea.evidencias),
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
        if u.rol not in (RolUsuario.TECNICO, RolUsuario.ADMIN):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"El usuario '{u.nombre_completo}' tiene rol {u.rol.value} y no puede "
                    "ser asignado como responsable operativo de mantenimiento."
                ),
            )

    return [found_map[uid] for uid in responsable_ids]


def _validate_no_descanso_on_date(
    db: Session,
    responsable_ids: list[int],
    fecha: date,
) -> None:
    if not responsable_ids:
        return
    resting = list(
        db.scalars(
            select(HorarioTecnico)
            .options(joinedload(HorarioTecnico.usuario))
            .where(
                HorarioTecnico.usuario_id.in_(responsable_ids),
                HorarioTecnico.fecha == fecha,
                HorarioTecnico.es_descanso.is_(True),
            )
        ).all()
    )
    if resting:
        names = ", ".join(
            r.usuario.nombre_completo if r.usuario else f"ID {r.usuario_id}"
            for r in resting
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"No se puede asignar la tarea el {fecha}: {names} tiene(n) día de DESCANSO asignado.",
        )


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
    tipo_mantenimiento: TipoMantenimiento | None = None,
    prioridad: PrioridadTarea | None = None,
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
        if tipo_mantenimiento is None:
            tipo_mantenimiento = pm.tipo_mantenimiento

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
        "tipo_mantenimiento": tipo_mantenimiento or TipoMantenimiento.PREVENTIVO,
        "prioridad": prioridad or PrioridadTarea.MEDIA,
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
            selectinload(PlanificacionSemanal.historial).options(
                joinedload(PlanificacionHistorialCambio.usuario)
            ),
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
            selectinload(PlanificacionSemanal.historial).options(
                joinedload(PlanificacionHistorialCambio.usuario)
            ),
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
            tipo_mantenimiento=t_data.tipo_mantenimiento,
            prioridad=t_data.prioridad,
        )
        responsables = _resolve_responsables(db, t_data.responsable_ids)
        _validate_no_descanso_on_date(db, t_data.responsable_ids, t_data.fecha_programada)
        nueva_tarea = PlanificacionTarea(
            planificacion_id=semana.id,
            estado=t_data.estado,
            hora_inicio=t_data.hora_inicio,
            hora_fin=t_data.hora_fin,
            unidad_ref=t_data.unidad_ref,
            apoyo_externo=t_data.apoyo_externo,
            primer_responsable_id=t_data.responsable_ids[0] if t_data.responsable_ids else None,
            responsables=responsables,
            **hydrated,
        )
        db.add(nueva_tarea)
        db.flush()
        _sync_tarea_to_bitacora(db, nueva_tarea, actor.id)
        _record_planificacion_history(
            db,
            semana.id,
            actor.id,
            "TAREA_PROGRAMADA",
            f"Programó '{nueva_tarea.actividad}' para el {nueva_tarea.fecha_programada}.",
            tarea_id=nueva_tarea.id,
        )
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
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Por política de auditoría no se permite eliminar semanas planificadas.",
    )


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
            tipo_mantenimiento=t_data.tipo_mantenimiento,
            prioridad=t_data.prioridad,
        )
        responsables = _resolve_responsables(db, t_data.responsable_ids)
        _validate_no_descanso_on_date(db, t_data.responsable_ids, t_data.fecha_programada)
        tarea = PlanificacionTarea(
            planificacion_id=semana.id,
            estado=t_data.estado,
            hora_inicio=t_data.hora_inicio,
            hora_fin=t_data.hora_fin,
            unidad_ref=t_data.unidad_ref,
            apoyo_externo=t_data.apoyo_externo,
            primer_responsable_id=t_data.responsable_ids[0] if t_data.responsable_ids else None,
            responsables=responsables,
            **hydrated,
        )
        db.add(tarea)
        db.flush()
        _sync_tarea_to_bitacora(db, tarea, actor.id)
        _record_planificacion_history(
            db,
            semana.id,
            actor.id,
            "TAREA_PROGRAMADA",
            f"Programó '{tarea.actividad}' para el {tarea.fecha_programada}.",
            tarea_id=tarea.id,
        )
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


def create_tarea_manual(
    db: Session,
    payload: PlanificacionTareaManualCreate,
    actor: Usuario,
) -> tuple[PlanificacionTarea, list[WsNotification]]:
    """Crea una actividad manual para el usuario actual (sin Plan Maestro), auto-creando la semana ISO si no existe."""
    iso_year, iso_week, _ = payload.fecha_programada.isocalendar()
    semana = db.scalar(
        select(PlanificacionSemanal).where(
            PlanificacionSemanal.anio == iso_year,
            PlanificacionSemanal.numero_semana == iso_week,
        )
    )
    if semana is None:
        semana = PlanificacionSemanal(
            anio=iso_year,
            numero_semana=iso_week,
            fecha_inicio=date.fromisocalendar(iso_year, iso_week, 1),
            fecha_fin=date.fromisocalendar(iso_year, iso_week, 7),
            creado_por_id=actor.id,
        )
        db.add(semana)
        db.flush()

    hydrated = _validate_and_hydrate_task_fields(
        db=db,
        semana=semana,
        plan_maestro_id=None,
        activo_id=payload.activo_id,
        area_equipo_texto=payload.area_equipo_texto,
        fecha_programada=payload.fecha_programada,
        actividad=payload.actividad,
        tiempo_estimado_min=payload.tiempo_estimado_min,
        frecuencia=None,
        cantidad_unidades=payload.cantidad_unidades,
        tipo_mantenimiento=payload.tipo_mantenimiento,
        prioridad=payload.prioridad,
    )
    tarea = PlanificacionTarea(
        planificacion_id=semana.id,
        estado=EstadoTarea.PENDIENTE,
        hora_inicio=payload.hora_inicio,
        hora_fin=payload.hora_fin,
        unidad_ref=payload.unidad_ref,
        primer_responsable_id=actor.id,
        responsables=[actor],
        **hydrated,
    )
    db.add(tarea)
    db.flush()
    _sync_tarea_to_bitacora(db, tarea, actor.id)
    _record_planificacion_history(
        db,
        semana.id,
        actor.id,
        "TAREA_MANUAL_CREADA",
        f"Creó actividad manual '{tarea.actividad}' para el {tarea.fecha_programada}.",
        tarea_id=tarea.id,
    )
    db.commit()

    loaded = get_tarea_or_404(db, tarea.id)
    notifications = [
        WsNotification(
            target_user_ids=None,
            target_role=RolUsuario.ADMIN.value,
            payload=_build_task_ws_payload("planificacion.tarea_asignada", loaded, actor),
        )
    ]
    return loaded, notifications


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
    new_tipo_mtto = changes.get("tipo_mantenimiento", tarea.tipo_mantenimiento)
    new_prioridad = changes.get("prioridad", tarea.prioridad)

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
        tipo_mantenimiento=new_tipo_mtto,
        prioridad=new_prioridad,
    )

    for field, value in hydrated.items():
        setattr(tarea, field, value)

    for extra_field in ("estado", "unidad_ref", "apoyo_externo", "hora_inicio", "hora_fin"):
        if extra_field in changes:
            setattr(tarea, extra_field, changes[extra_field])

    if "responsable_ids" in changes and changes["responsable_ids"] is not None:
        _validate_no_descanso_on_date(db, changes["responsable_ids"], new_fecha)
        tarea.responsables = _resolve_responsables(db, changes["responsable_ids"])
        tarea.primer_responsable_id = (
            changes["responsable_ids"][0] if changes["responsable_ids"] else None
        )
    elif "fecha_programada" in changes:
        _validate_no_descanso_on_date(db, list(old_responsable_ids), new_fecha)

    _sync_tarea_to_bitacora(db, tarea, actor.id)
    _record_planificacion_history(
        db,
        tarea.planificacion_id,
        actor.id,
        "TAREA_ACTUALIZADA",
        f"Actualizó tarea '{tarea.actividad}' ({', '.join(sorted(changes.keys()))}).",
        tarea_id=tarea.id,
    )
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
        if nuevo_estado == EstadoTarea.COMPLETADA:
            has_obs = bool((tarea.evidencia_observacion or "").strip())
            has_photo = len(tarea.evidencias or []) >= 1
            if not has_obs or not has_photo:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Para completar la tarea debes registrar la observación y subir al menos una foto en Evidencias.",
                )
        _close_active_segment(tarea, now)
        tarea.en_pausa = False

    old_estado_val = tarea.estado.value if hasattr(tarea.estado, "value") else str(tarea.estado)
    tarea.estado = nuevo_estado
    _sync_tarea_to_bitacora(db, tarea, actor.id)
    _record_planificacion_history(
        db,
        tarea.planificacion_id,
        actor.id,
        "ESTADO_CAMBIADO",
        f"Cambió estado de '{tarea.actividad}' de {old_estado_val} a {nuevo_estado.value}.",
        tarea_id=tarea.id,
    )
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
    _sync_tarea_to_bitacora(db, tarea, actor.id)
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
    _sync_tarea_to_bitacora(db, tarea, actor.id)
    db.commit()

    updated = get_tarea_or_404(db, tarea.id)
    return updated, _build_task_status_notifications(
        "planificacion.tarea_reanudada",
        updated,
        actor,
        assigned_ids,
    )


def delete_tarea(db: Session, tarea_id: int) -> None:
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Por política de auditoría no se permite eliminar tareas planificadas. Puedes reprogramarlas o moverlas a otra semana.",
    )


def _get_tarea_evidencias_or_404(db: Session, tarea_id: int) -> PlanificacionTarea:
    stmt = (
        select(PlanificacionTarea)
        .options(
            selectinload(PlanificacionTarea.responsables),
            joinedload(PlanificacionTarea.evidencia_actualizada_por),
            joinedload(PlanificacionTarea.firmado_por),
            selectinload(PlanificacionTarea.evidencias).options(
                joinedload(PlanificacionTareaEvidencia.subido_por)
            ),
        )
        .where(PlanificacionTarea.id == tarea_id)
    )
    tarea = db.scalar(stmt)
    if tarea is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tarea planificada con id {tarea_id} no encontrada.",
        )
    return tarea


def serialize_tarea_evidencia_foto(
    ev: PlanificacionTareaEvidencia,
) -> PlanificacionTareaEvidenciaFotoResponse:
    return PlanificacionTareaEvidenciaFotoResponse(
        id=ev.id,
        planificacion_tarea_id=ev.planificacion_tarea_id,
        foto_key=ev.foto_url,
        foto_url=storage_service.generate_presigned_url(ev.foto_url),
        subido_por_id=ev.subido_por_id,
        created_at=ev.created_at,
        subido_por=(
            ResponsableResumenResponse.model_validate(ev.subido_por)
            if ev.subido_por
            else None
        ),
    )


def serialize_tarea_evidencias(tarea: PlanificacionTarea) -> PlanificacionTareaEvidenciasResponse:
    primer_id = tarea.primer_responsable_id or (
        tarea.responsables[0].id if tarea.responsables else None
    )
    # Ordenar responsables poniendo primero al primer_responsable_id
    responsables_sorted = list(tarea.responsables or [])
    if primer_id is not None:
        responsables_sorted.sort(key=lambda u: (0 if u.id == primer_id else 1, u.id))

    return PlanificacionTareaEvidenciasResponse(
        id=tarea.id,
        actividad=tarea.actividad,
        estado=tarea.estado,
        primer_responsable_id=primer_id,
        evidencia_observacion=tarea.evidencia_observacion,
        evidencia_actualizada_por=(
            ResponsableResumenResponse.model_validate(tarea.evidencia_actualizada_por)
            if tarea.evidencia_actualizada_por
            else None
        ),
        evidencia_actualizada_at=tarea.evidencia_actualizada_at,
        firma_tecnico_img=tarea.firma_tecnico_img,
        firmado_por=(
            ResponsableResumenResponse.model_validate(tarea.firmado_por)
            if tarea.firmado_por
            else None
        ),
        firmado_at=tarea.firmado_at,
        conciliacion_piezas=list(tarea.conciliacion_piezas or []),
        responsables=[ResponsableResumenResponse.model_validate(u) for u in responsables_sorted],
        evidencias=[serialize_tarea_evidencia_foto(ev) for ev in (tarea.evidencias or [])],
    )


def get_tarea_evidencias(db: Session, tarea_id: int, actor: Usuario) -> PlanificacionTareaEvidenciasResponse:
    tarea = _get_tarea_evidencias_or_404(db, tarea_id)
    _check_task_actor_permission(tarea, actor)
    return serialize_tarea_evidencias(tarea)


def _ensure_tarea_iniciada_para_evidencias(tarea: PlanificacionTarea) -> None:
    if tarea.estado not in (EstadoTarea.EN_PROCESO, EstadoTarea.COMPLETADA):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Debes iniciar la tarea antes de subir o modificar evidencias.",
        )


def update_tarea_evidencias(
    db: Session,
    tarea_id: int,
    payload: PlanificacionTareaEvidenciasUpdate,
    actor: Usuario,
) -> PlanificacionTareaEvidenciasResponse:
    tarea = _get_tarea_evidencias_or_404(db, tarea_id)
    _check_task_actor_permission(tarea, actor)
    _ensure_tarea_iniciada_para_evidencias(tarea)

    fields_set = payload.model_fields_set
    if "evidencia_observacion" in fields_set:
        tarea.evidencia_observacion = payload.evidencia_observacion
        tarea.evidencia_actualizada_por_id = actor.id
        tarea.evidencia_actualizada_at = datetime.now(timezone.utc)

    if "conciliacion_piezas" in fields_set and payload.conciliacion_piezas is not None:
        cleaned_piezas = [
            {
                "ingreso": (p.ingreso or "").strip(),
                "egreso": (p.egreso or "").strip(),
                "justificacion": (p.justificacion or "").strip(),
            }
            for p in payload.conciliacion_piezas
            if (p.ingreso or "").strip() or (p.egreso or "").strip() or (p.justificacion or "").strip()
        ]
        tarea.conciliacion_piezas = cleaned_piezas

    if "firma_tecnico_img" in fields_set and payload.firma_tecnico_img != tarea.firma_tecnico_img:
        primer_id = tarea.primer_responsable_id or (
            tarea.responsables[0].id if tarea.responsables else None
        )
        if primer_id is not None and actor.id != primer_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Solo el primer técnico asignado a la tarea puede firmar.",
            )
        if payload.firma_tecnico_img:
            tarea.firma_tecnico_img = payload.firma_tecnico_img
            tarea.firmado_por_id = actor.id
            tarea.firmado_at = datetime.now(timezone.utc)
        else:
            tarea.firma_tecnico_img = None
            tarea.firmado_por_id = None
            tarea.firmado_at = None

    _sync_tarea_to_bitacora(db, tarea, actor.id)
    db.commit()
    reloaded = _get_tarea_evidencias_or_404(db, tarea_id)
    return serialize_tarea_evidencias(reloaded)


def upload_tarea_evidencia_foto(
    db: Session,
    tarea_id: int,
    file: UploadFile,
    actor: Usuario,
) -> PlanificacionTareaEvidenciaFotoResponse:
    tarea = _get_tarea_evidencias_or_404(db, tarea_id)
    _check_task_actor_permission(tarea, actor)
    _ensure_tarea_iniciada_para_evidencias(tarea)

    content_type = file.content_type or "image/jpeg"
    if not content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Solo se permiten archivos de imagen como evidencia.",
        )

    object_key = storage_service.upload_file(
        file_obj=file.file,
        filename=file.filename or "evidencia.jpg",
        prefix="tareas",
        content_type=content_type,
    )
    ev = PlanificacionTareaEvidencia(
        planificacion_tarea_id=tarea.id,
        foto_url=object_key,
        subido_por_id=actor.id,
    )
    db.add(ev)
    db.flush()
    _sync_tarea_to_bitacora(db, tarea, actor.id, add_foto=(ev.foto_url, actor.id))
    db.commit()
    db.refresh(ev)
    ev_loaded = db.scalar(
        select(PlanificacionTareaEvidencia)
        .options(joinedload(PlanificacionTareaEvidencia.subido_por))
        .where(PlanificacionTareaEvidencia.id == ev.id)
    )
    return serialize_tarea_evidencia_foto(ev_loaded)


def delete_tarea_evidencia_foto(
    db: Session,
    tarea_id: int,
    evidencia_id: int,
    actor: Usuario,
) -> None:
    tarea = _get_tarea_evidencias_or_404(db, tarea_id)
    _check_task_actor_permission(tarea, actor)
    _ensure_tarea_iniciada_para_evidencias(tarea)

    ev = db.scalar(
        select(PlanificacionTareaEvidencia).where(
            PlanificacionTareaEvidencia.id == evidencia_id,
            PlanificacionTareaEvidencia.planificacion_tarea_id == tarea_id,
        )
    )
    if ev is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Foto de evidencia no encontrada.",
        )
    storage_service.delete_file(ev.foto_url)
    _sync_tarea_to_bitacora(db, tarea, actor.id, remove_foto_url=ev.foto_url)
    db.delete(ev)
    db.commit()


def _sync_tarea_to_bitacora(
    db: Session,
    tarea: PlanificacionTarea,
    actor_id: int,
    add_foto: tuple[str, int] | None = None,
    remove_foto_url: str | None = None,
) -> None:
    """Mantiene sincronizado cada registro de PlanificacionTarea en bitacora_mantenimiento."""
    from app.modules.bitacora.models import BitacoraEvidencia, BitacoraMantenimiento, PrioridadTarea

    bit = db.scalar(
        select(BitacoraMantenimiento).where(
            BitacoraMantenimiento.planificacion_tarea_id == tarea.id
        )
    )
    iso_year, iso_week, _ = tarea.fecha_programada.isocalendar()
    if bit is None:
        bit = BitacoraMantenimiento(
            planificacion_tarea_id=tarea.id,
            anio=iso_year,
            numero_semana=iso_week,
            activo_id=tarea.activo_id,
            equipo_texto=tarea.area_equipo_texto,
            unidad_ref=tarea.unidad_ref,
            actividad_realizada=tarea.actividad,
            estado=tarea.estado,
            tipo_mantenimiento=tarea.tipo_mantenimiento,
            prioridad=tarea.prioridad or PrioridadTarea.MEDIA,
            fecha_inicio=tarea.fecha_programada,
            fecha_fin=date.today() if tarea.estado == EstadoTarea.COMPLETADA else None,
            tiempo_acumulado_seg=tarea.tiempo_acumulado_seg,
            inicio_tramo_at=tarea.inicio_tramo_at,
            en_pausa=tarea.en_pausa,
            observaciones=tarea.evidencia_observacion,
            registrado_por_id=tarea.primer_responsable_id or actor_id,
            responsables=list(tarea.responsables or []),
        )
        db.add(bit)
        db.flush()
    else:
        bit.anio = iso_year
        bit.numero_semana = iso_week
        bit.activo_id = tarea.activo_id
        bit.equipo_texto = tarea.area_equipo_texto
        bit.unidad_ref = tarea.unidad_ref
        bit.actividad_realizada = tarea.actividad
        bit.estado = tarea.estado
        bit.tipo_mantenimiento = tarea.tipo_mantenimiento
        bit.prioridad = tarea.prioridad or PrioridadTarea.MEDIA
        bit.fecha_inicio = tarea.fecha_programada
        bit.fecha_fin = date.today() if tarea.estado == EstadoTarea.COMPLETADA else None
        bit.tiempo_acumulado_seg = tarea.tiempo_acumulado_seg
        bit.inicio_tramo_at = tarea.inicio_tramo_at
        bit.en_pausa = tarea.en_pausa
        bit.observaciones = tarea.evidencia_observacion
        bit.responsables = list(tarea.responsables or [])

    if add_foto is not None:
        foto_key, subido_por_id = add_foto
        db.add(
            BitacoraEvidencia(
                bitacora_id=bit.id,
                observacion=tarea.evidencia_observacion,
                foto_url=foto_key,
                subido_por_id=subido_por_id,
            )
        )
    if remove_foto_url is not None:
        ev_bit = db.scalar(
            select(BitacoraEvidencia).where(
                BitacoraEvidencia.bitacora_id == bit.id,
                BitacoraEvidencia.foto_url == remove_foto_url,
            )
        )
        if ev_bit is not None:
            db.delete(ev_bit)


# =========================================================
# HORARIOS DE TRABAJO POR TÉCNICO Y DÍA
# =========================================================
def list_horarios_tecnicos(
    db: Session,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    usuario_id: int | None = None,
) -> list[HorarioTecnico]:
    stmt = (
        select(HorarioTecnico)
        .options(joinedload(HorarioTecnico.usuario))
        .order_by(HorarioTecnico.fecha.asc(), HorarioTecnico.usuario_id.asc())
    )
    if fecha_desde is not None:
        stmt = stmt.where(HorarioTecnico.fecha >= fecha_desde)
    if fecha_hasta is not None:
        stmt = stmt.where(HorarioTecnico.fecha <= fecha_hasta)
    if usuario_id is not None:
        stmt = stmt.where(HorarioTecnico.usuario_id == usuario_id)
    return list(db.scalars(stmt).all())


def upsert_horarios_lote(
    db: Session,
    payload: HorarioTecnicoLoteUpsert,
    actor: Usuario,
) -> tuple[list[HorarioTecnico], list[WsNotification]]:
    user_ids = sorted({item.usuario_id for item in payload.items})
    valid_users = {
        u.id: u
        for u in db.scalars(select(Usuario).where(Usuario.id.in_(user_ids))).all()
        if u.activo
    }
    missing = [uid for uid in user_ids if uid not in valid_users]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Técnicos no encontrados o inactivos: {missing}.",
        )

    pairs = [(item.usuario_id, item.fecha) for item in payload.items]
    min_fecha = min(p[1] for p in pairs)
    max_fecha = max(p[1] for p in pairs)
    existing_rows = list(
        db.scalars(
            select(HorarioTecnico).where(
                HorarioTecnico.usuario_id.in_(user_ids),
                HorarioTecnico.fecha >= min_fecha,
                HorarioTecnico.fecha <= max_fecha,
            )
        ).all()
    )
    existing_map = {(r.usuario_id, r.fecha): r for r in existing_rows}

    saved_ids: list[int] = []
    for item in payload.items:
        row = existing_map.get((item.usuario_id, item.fecha))
        if row is None:
            row = HorarioTecnico(
                usuario_id=item.usuario_id,
                fecha=item.fecha,
                hora_inicio=None if item.es_descanso else item.hora_inicio,
                hora_fin=None if item.es_descanso else item.hora_fin,
                turno_nombre=item.turno_nombre or ("Descanso" if item.es_descanso else None),
                es_descanso=item.es_descanso,
                observacion=item.observacion,
                creado_por_id=actor.id,
            )
            db.add(row)
            db.flush()
            existing_map[(item.usuario_id, item.fecha)] = row
        else:
            row.hora_inicio = None if item.es_descanso else item.hora_inicio
            row.hora_fin = None if item.es_descanso else item.hora_fin
            row.turno_nombre = item.turno_nombre or ("Descanso" if item.es_descanso else None)
            row.es_descanso = item.es_descanso
            row.observacion = item.observacion
            row.creado_por_id = actor.id
        saved_ids.append(row.id)

    db.commit()
    saved = list(
        db.scalars(
            select(HorarioTecnico)
            .options(joinedload(HorarioTecnico.usuario))
            .where(HorarioTecnico.id.in_(saved_ids))
            .order_by(HorarioTecnico.fecha.asc(), HorarioTecnico.usuario_id.asc())
        ).all()
    )
    notified_users = [uid for uid in user_ids if uid != actor.id]
    notifications: list[WsNotification] = []
    if notified_users:
        notifications.append(
            WsNotification(
                target_user_ids=notified_users,
                target_role=None,
                payload={
                    "event": "planificacion.tarea_actualizada",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "data": {
                        "actividad": f"Horario de trabajo actualizado ({min_fecha} al {max_fecha})",
                        "area_equipo_texto": "Turno asignado",
                    },
                },
            )
        )
    return saved, notifications


def delete_horario_tecnico(db: Session, horario_id: int) -> None:
    row = db.get(HorarioTecnico, horario_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Horario no encontrado.",
        )
    db.delete(row)
    db.commit()


# =========================================================
# AUDITORÍA Y MOVIMIENTO DE TAREAS ENTRE SEMANAS
# =========================================================
def _record_planificacion_history(
    db: Session,
    planificacion_id: int,
    usuario_id: int,
    accion: str,
    detalle: str,
    tarea_id: int | None = None,
) -> None:
    db.add(
        PlanificacionHistorialCambio(
            planificacion_id=planificacion_id,
            tarea_id=tarea_id,
            usuario_id=usuario_id,
            accion=accion,
            detalle=detalle,
        )
    )


def list_semana_historial(db: Session, planificacion_id: int) -> list[PlanificacionHistorialCambio]:
    get_semana_detalle_or_404(db, planificacion_id)
    return list(
        db.scalars(
            select(PlanificacionHistorialCambio)
            .options(joinedload(PlanificacionHistorialCambio.usuario))
            .where(PlanificacionHistorialCambio.planificacion_id == planificacion_id)
            .order_by(
                PlanificacionHistorialCambio.created_at.desc(),
                PlanificacionHistorialCambio.id.desc(),
            )
        ).all()
    )


def mover_tareas_a_semana(
    db: Session,
    payload: MoverTareasSemanaRequest,
    actor: Usuario,
) -> dict[str, Any]:
    try:
        iso_start = date.fromisocalendar(payload.anio_destino, payload.numero_semana_destino, 1)
        iso_end = date.fromisocalendar(payload.anio_destino, payload.numero_semana_destino, 7)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Semana ISO inválida: {payload.anio_destino}-S{payload.numero_semana_destino:02d}.",
        ) from exc

    if payload.fecha_destino < iso_start or payload.fecha_destino > iso_end:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"La fecha destino ({payload.fecha_destino}) debe estar dentro de la semana {payload.anio_destino}-S{payload.numero_semana_destino:02d} ({iso_start} al {iso_end}).",
        )

    dest_semana = db.scalar(
        select(PlanificacionSemanal).where(
            PlanificacionSemanal.anio == payload.anio_destino,
            PlanificacionSemanal.numero_semana == payload.numero_semana_destino,
        )
    )
    if dest_semana is None:
        dest_semana = PlanificacionSemanal(
            anio=payload.anio_destino,
            numero_semana=payload.numero_semana_destino,
            fecha_inicio=iso_start,
            fecha_fin=iso_end,
            creado_por_id=actor.id,
        )
        db.add(dest_semana)
        db.flush()
        _record_planificacion_history(
            db,
            dest_semana.id,
            actor.id,
            "SEMANA_CREADA",
            f"Semana {dest_semana.anio}-S{dest_semana.numero_semana:02d} creada al reprogramar tareas.",
        )

    tareas = list(
        db.scalars(
            select(PlanificacionTarea)
            .options(*_tarea_query_options())
            .where(PlanificacionTarea.id.in_(payload.tarea_ids))
        ).all()
    )
    t_map = {t.id: t for t in tareas}
    missing = [tid for tid in payload.tarea_ids if tid not in t_map]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tareas no encontradas: {missing}.",
        )

    for t in tareas:
        if t.estado == EstadoTarea.COMPLETADA:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"La tarea '{t.actividad}' ya está COMPLETADA y no se puede mover.",
            )
        _validate_no_descanso_on_date(db, [u.id for u in t.responsables], payload.fecha_destino)

    motivo_txt = f" Motivo: {payload.motivo}" if payload.motivo else ""
    for t in tareas:
        origen_sem = t.planificacion
        origen_label = (
            f"{origen_sem.anio}-S{origen_sem.numero_semana:02d}"
            if origen_sem
            else str(t.planificacion_id)
        )
        origen_id = t.planificacion_id
        fecha_anterior = t.fecha_programada

        t.planificacion_id = dest_semana.id
        t.fecha_programada = payload.fecha_destino
        t.estado = EstadoTarea.PENDIENTE
        t.en_pausa = False
        t.inicio_tramo_at = None
        _sync_tarea_to_bitacora(db, t, actor.id)

        _record_planificacion_history(
            db,
            origen_id,
            actor.id,
            "TAREA_MOVIDA_SALIDA",
            f"Tarea '{t.actividad}' (del {fecha_anterior}) movida a semana {dest_semana.anio}-S{dest_semana.numero_semana:02d} ({payload.fecha_destino}).{motivo_txt}",
            tarea_id=t.id,
        )
        if dest_semana.id != origen_id:
            _record_planificacion_history(
                db,
                dest_semana.id,
                actor.id,
                "TAREA_MOVIDA_ENTRADA",
                f"Tarea '{t.actividad}' recibida desde semana {origen_label} (fecha anterior {fecha_anterior}).{motivo_txt}",
                tarea_id=t.id,
            )

    db.commit()
    return {
        "movidas": len(tareas),
        "semana_destino_id": dest_semana.id,
        "anio_destino": dest_semana.anio,
        "numero_semana_destino": dest_semana.numero_semana,
    }
