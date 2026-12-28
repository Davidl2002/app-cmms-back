from datetime import date, datetime, timezone
import io
import math
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.storage import storage_service
from app.modules.activos.models import Activo, TipoMantenimiento
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.bitacora.models import (
    BitacoraEvidencia,
    BitacoraMantenimiento,
    PrioridadTarea,
    bitacora_responsables,
)
from app.modules.bitacora.schemas import (
    BitacoraCreate,
    BitacoraDetalleResponse,
    BitacoraEvidenciaResponse,
    BitacoraGenerarOTRequest,
    BitacoraResumenResponse,
    BitacoraUpdate,
)
from app.modules.ordenes_trabajo import service as ot_service
from app.modules.ordenes_trabajo.schemas import OrdenTrabajoCreate, OTChecklistItemCreate
from app.modules.planificacion.models import EstadoTarea
from app.modules.planificacion.schemas import ResponsableResumenResponse
from app.modules.planificacion.service import WsNotification

ALLOWED_IMAGE_CONTENT_TYPES = ot_service.ALLOWED_IMAGE_CONTENT_TYPES
MAX_EVIDENCE_BYTES = ot_service.MAX_EVIDENCE_BYTES


def _bitacora_detail_options() -> tuple[Any, ...]:
    return (
        joinedload(BitacoraMantenimiento.activo),
        joinedload(BitacoraMantenimiento.orden_trabajo),
        joinedload(BitacoraMantenimiento.registrado_por),
        selectinload(BitacoraMantenimiento.responsables),
        selectinload(BitacoraMantenimiento.evidencias).options(
            joinedload(BitacoraEvidencia.subido_por),
        ),
    )


def serialize_bitacora_evidencia(ev: BitacoraEvidencia) -> BitacoraEvidenciaResponse:
    signed_url = storage_service.generate_presigned_url(ev.foto_url)
    return BitacoraEvidenciaResponse(
        id=ev.id,
        bitacora_id=ev.bitacora_id,
        observacion=ev.observacion,
        foto_key=ev.foto_url,
        foto_url=signed_url,
        subido_por_id=ev.subido_por_id,
        created_at=ev.created_at,
        subido_por=(
            ResponsableResumenResponse.model_validate(ev.subido_por)
            if ev.subido_por
            else None
        ),
    )


def serialize_bitacora_detalle(registro: BitacoraMantenimiento) -> BitacoraDetalleResponse:
    return BitacoraDetalleResponse(
        id=registro.id,
        anio=registro.anio,
        numero_semana=registro.numero_semana,
        activo_id=registro.activo_id,
        equipo_texto=registro.equipo_texto,
        unidad_ref=registro.unidad_ref,
        descripcion_hallazgo=registro.descripcion_hallazgo,
        actividad_realizada=registro.actividad_realizada,
        estado=registro.estado,
        tipo_mantenimiento=registro.tipo_mantenimiento,
        prioridad=registro.prioridad,
        fecha_inicio=registro.fecha_inicio,
        fecha_fin=registro.fecha_fin,
        tiempo_empleado_min=registro.tiempo_empleado_min,
        tiempo_acumulado_seg=registro.tiempo_acumulado_seg,
        inicio_tramo_at=registro.inicio_tramo_at,
        en_pausa=registro.en_pausa,
        ot_id=registro.ot_id,
        observaciones=registro.observaciones,
        registrado_por_id=registro.registrado_por_id,
        created_at=registro.created_at,
        updated_at=registro.updated_at,
        activo=registro.activo,
        orden_trabajo=registro.orden_trabajo,
        registrado_por=registro.registrado_por,
        responsables=[
            ResponsableResumenResponse.model_validate(u) for u in registro.responsables
        ],
        evidencias=[serialize_bitacora_evidencia(ev) for ev in registro.evidencias],
    )


def _build_bitacora_ws_payload(
    event: str,
    registro: BitacoraMantenimiento,
    actor: Usuario,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "bitacora_id": registro.id,
        "anio": registro.anio,
        "numero_semana": registro.numero_semana,
        "activo_id": registro.activo_id,
        "activo_codigo": registro.activo.codigo_activo if registro.activo else None,
        "activo_nombre": registro.activo.nombre if registro.activo else None,
        "equipo_texto": registro.equipo_texto,
        "prioridad": (
            registro.prioridad.value
            if isinstance(registro.prioridad, PrioridadTarea)
            else str(registro.prioridad)
        ),
        "estado": (
            registro.estado.value
            if isinstance(registro.estado, EstadoTarea)
            else str(registro.estado)
        ),
        "descripcion_hallazgo": registro.descripcion_hallazgo,
        "actividad_realizada": registro.actividad_realizada,
        "ot_id": registro.ot_id,
        "codigo_ot": registro.orden_trabajo.codigo_ot if registro.orden_trabajo else None,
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


def _ensure_not_verificador(actor: Usuario) -> None:
    if actor.rol == RolUsuario.VERIFICADOR:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El rol VERIFICADOR no tiene permisos de escritura en la bitácora operativa.",
        )


def _check_bitacora_edit_permission(registro: BitacoraMantenimiento, actor: Usuario) -> None:
    if actor.rol in (RolUsuario.SUPERADMIN, RolUsuario.ADMIN):
        return
    _ensure_not_verificador(actor)
    assigned_ids = {u.id for u in registro.responsables}
    if registro.registrado_por_id != actor.id and actor.id not in assigned_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo el autor, los técnicos responsables o Jefatura pueden modificar este registro.",
        )


def _resolve_responsables(db: Session, responsable_ids: list[int]) -> list[Usuario]:
    if not responsable_ids:
        return []
    usuarios = list(db.scalars(select(Usuario).where(Usuario.id.in_(responsable_ids))).all())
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
                detail=f"El usuario '{u.nombre_completo}' (id={u.id}) está inactivo.",
            )
        if u.rol == RolUsuario.VERIFICADOR:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No se puede asignar un usuario VERIFICADOR como responsable de mantenimiento.",
            )
    return [found_map[uid] for uid in responsable_ids]


# =========================================================
# CONSULTAS Y REGISTRO EN BITÁCORA (RM-BTM-01)
# =========================================================
def get_bitacora_or_404(db: Session, bitacora_id: int) -> BitacoraMantenimiento:
    stmt = (
        select(BitacoraMantenimiento)
        .options(*_bitacora_detail_options())
        .where(BitacoraMantenimiento.id == bitacora_id)
    )
    registro = db.scalar(stmt)
    if registro is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Registro de bitácora con id {bitacora_id} no encontrado.",
        )
    return registro


def list_bitacora(
    db: Session,
    page: int = 1,
    page_size: int = 20,
    anio: int | None = None,
    numero_semana: int | None = None,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    activo_id: int | None = None,
    prioridad: PrioridadTarea | None = None,
    estado: EstadoTarea | None = None,
    tipo_mantenimiento: TipoMantenimiento | None = None,
    responsable_id: int | None = None,
    tiene_ot: bool | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    filters = []
    needs_activo_outerjoin = bool(q and q.strip())

    if anio is not None:
        filters.append(BitacoraMantenimiento.anio == anio)
    if numero_semana is not None:
        filters.append(BitacoraMantenimiento.numero_semana == numero_semana)
    if fecha_desde is not None:
        filters.append(BitacoraMantenimiento.fecha_inicio >= fecha_desde)
    if fecha_hasta is not None:
        filters.append(BitacoraMantenimiento.fecha_inicio <= fecha_hasta)
    if activo_id is not None:
        filters.append(BitacoraMantenimiento.activo_id == activo_id)
    if prioridad is not None:
        filters.append(BitacoraMantenimiento.prioridad == prioridad)
    if estado is not None:
        filters.append(BitacoraMantenimiento.estado == estado)
    if tipo_mantenimiento is not None:
        filters.append(BitacoraMantenimiento.tipo_mantenimiento == tipo_mantenimiento)
    if tiene_ot is True:
        filters.append(BitacoraMantenimiento.ot_id.is_not(None))
    elif tiene_ot is False:
        filters.append(BitacoraMantenimiento.ot_id.is_(None))
    if responsable_id is not None:
        filters.append(
            or_(
                BitacoraMantenimiento.registrado_por_id == responsable_id,
                BitacoraMantenimiento.id.in_(
                    select(bitacora_responsables.c.bitacora_id).where(
                        bitacora_responsables.c.usuario_id == responsable_id
                    )
                ),
            )
        )
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                BitacoraMantenimiento.equipo_texto.ilike(pattern),
                BitacoraMantenimiento.descripcion_hallazgo.ilike(pattern),
                BitacoraMantenimiento.actividad_realizada.ilike(pattern),
                BitacoraMantenimiento.observaciones.ilike(pattern),
                Activo.codigo_activo.ilike(pattern),
                Activo.nombre.ilike(pattern),
            )
        )

    count_stmt = select(func.count()).select_from(BitacoraMantenimiento)
    stmt = select(BitacoraMantenimiento).options(
        joinedload(BitacoraMantenimiento.activo),
        joinedload(BitacoraMantenimiento.orden_trabajo),
        joinedload(BitacoraMantenimiento.registrado_por),
        selectinload(BitacoraMantenimiento.responsables),
    )

    if needs_activo_outerjoin:
        count_stmt = count_stmt.outerjoin(BitacoraMantenimiento.activo)
        stmt = stmt.outerjoin(BitacoraMantenimiento.activo)

    total = int(db.scalar(count_stmt.where(*filters)) or 0)
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    offset = (page - 1) * page_size

    registros = list(
        db.scalars(
            stmt.where(*filters)
            .order_by(BitacoraMantenimiento.fecha_inicio.desc(), BitacoraMantenimiento.id.desc())
            .offset(offset)
            .limit(page_size)
        ).all()
    )

    b_ids = [r.id for r in registros]
    ev_map: dict[int, int] = {}
    if b_ids:
        ev_rows = db.execute(
            select(BitacoraEvidencia.bitacora_id, func.count(BitacoraEvidencia.id).label("total"))
            .where(BitacoraEvidencia.bitacora_id.in_(b_ids))
            .group_by(BitacoraEvidencia.bitacora_id)
        ).all()
        for row in ev_rows:
            ev_map[row.bitacora_id] = int(row.total)

    items = [
        BitacoraResumenResponse(
            id=r.id,
            anio=r.anio,
            numero_semana=r.numero_semana,
            activo_id=r.activo_id,
            equipo_texto=r.equipo_texto,
            unidad_ref=r.unidad_ref,
            descripcion_hallazgo=r.descripcion_hallazgo,
            actividad_realizada=r.actividad_realizada,
            estado=r.estado,
            tipo_mantenimiento=r.tipo_mantenimiento,
            prioridad=r.prioridad,
            fecha_inicio=r.fecha_inicio,
            fecha_fin=r.fecha_fin,
            tiempo_empleado_min=r.tiempo_empleado_min,
            tiempo_acumulado_seg=r.tiempo_acumulado_seg,
            inicio_tramo_at=r.inicio_tramo_at,
            en_pausa=r.en_pausa,
            ot_id=r.ot_id,
            observaciones=r.observaciones,
            registrado_por_id=r.registrado_por_id,
            created_at=r.created_at,
            updated_at=r.updated_at,
            activo=r.activo,
            orden_trabajo=r.orden_trabajo,
            registrado_por=r.registrado_por,
            responsables=[
                ResponsableResumenResponse.model_validate(u) for u in r.responsables
            ],
            total_evidencias=ev_map.get(r.id, 0),
        )
        for r in registros
    ]

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


def create_bitacora(
    db: Session,
    data: BitacoraCreate,
    actor: Usuario,
) -> tuple[BitacoraMantenimiento, list[WsNotification]]:
    _ensure_not_verificador(actor)

    if data.activo_id is not None and db.get(Activo, data.activo_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Activo con id {data.activo_id} no encontrado.",
        )

    resp_ids = list(data.responsable_ids)
    if not resp_ids and actor.rol == RolUsuario.TECNICO:
        resp_ids = [actor.id]
    responsables = _resolve_responsables(db, resp_ids)

    assert data.fecha_inicio is not None and data.anio is not None and data.numero_semana is not None
    now = datetime.now(timezone.utc)
    registro = BitacoraMantenimiento(
        anio=data.anio,
        numero_semana=data.numero_semana,
        activo_id=data.activo_id,
        equipo_texto=data.equipo_texto,
        unidad_ref=data.unidad_ref,
        descripcion_hallazgo=data.descripcion_hallazgo,
        actividad_realizada=data.actividad_realizada,
        estado=data.estado,
        tipo_mantenimiento=data.tipo_mantenimiento,
        prioridad=data.prioridad,
        fecha_inicio=data.fecha_inicio,
        fecha_fin=data.fecha_fin,
        tiempo_empleado_min=data.tiempo_empleado_min,
        tiempo_acumulado_seg=0,
        inicio_tramo_at=now if data.estado == EstadoTarea.EN_PROCESO else None,
        en_pausa=False,
        observaciones=data.observaciones,
        registrado_por_id=actor.id,
        responsables=responsables,
    )
    db.add(registro)
    db.commit()

    loaded = get_bitacora_or_404(db, registro.id)
    payload = _build_bitacora_ws_payload("bitacora.registrada", loaded, actor)
    notifications: list[WsNotification] = []

    notified_admin_role = actor.rol != RolUsuario.ADMIN
    if notified_admin_role:
        notifications.append(
            WsNotification(
                target_user_ids=None,
                target_role=RolUsuario.ADMIN.value,
                payload=payload,
            )
        )
    other_resps = [
        u.id
        for u in loaded.responsables
        if u.id != actor.id and not (notified_admin_role and u.rol == RolUsuario.ADMIN)
    ]
    if other_resps:
        notifications.append(
            WsNotification(
                target_user_ids=other_resps,
                target_role=None,
                payload=payload,
            )
        )

    return loaded, notifications


def update_bitacora(
    db: Session,
    bitacora_id: int,
    data: BitacoraUpdate,
    actor: Usuario,
) -> BitacoraMantenimiento:
    registro = get_bitacora_or_404(db, bitacora_id)
    _check_bitacora_edit_permission(registro, actor)

    changes = data.model_dump(exclude_unset=True)
    new_activo_id = changes.get("activo_id", registro.activo_id)
    new_equipo_texto = changes.get("equipo_texto", registro.equipo_texto)
    if new_activo_id is None and not new_equipo_texto:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="El registro de bitácora debe conservar al menos activo_id o equipo_texto.",
        )

    if "activo_id" in changes and changes["activo_id"] is not None:
        if db.get(Activo, changes["activo_id"]) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Activo con id {changes['activo_id']} no encontrado.",
            )

    new_inicio = changes.get("fecha_inicio", registro.fecha_inicio)
    new_fin = changes.get("fecha_fin", registro.fecha_fin)
    if new_fin is not None and new_fin < new_inicio:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="fecha_fin no puede ser anterior a fecha_inicio.",
        )

    if "fecha_inicio" in changes and "anio" not in changes and "numero_semana" not in changes:
        iso = new_inicio.isocalendar()
        changes["anio"] = iso.year
        changes["numero_semana"] = iso.week

    if "responsable_ids" in changes:
        resp_ids = changes.pop("responsable_ids")
        if resp_ids is not None:
            registro.responsables = _resolve_responsables(db, resp_ids)

    target_estado = changes.get("estado", registro.estado)
    if target_estado == EstadoTarea.COMPLETADA and not registro.evidencias:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Debes subir o tomar por lo menos una fotografía antes de marcar este registro como COMPLETADA.",
        )

    now = datetime.now(timezone.utc)
    if "estado" in changes and changes["estado"] != registro.estado:
        if changes["estado"] == EstadoTarea.EN_PROCESO:
            registro.en_pausa = False
            registro.inicio_tramo_at = now
        elif changes["estado"] == EstadoTarea.COMPLETADA:
            if registro.inicio_tramo_at is not None and not registro.en_pausa:
                delta = int((now - registro.inicio_tramo_at).total_seconds())
                if delta > 0:
                    registro.tiempo_acumulado_seg += delta
            registro.inicio_tramo_at = None
            registro.en_pausa = False
            if registro.fecha_fin is None and "fecha_fin" not in changes:
                registro.fecha_fin = date.today()
            if (
                "tiempo_empleado_min" not in changes
                and registro.tiempo_empleado_min is None
                and registro.tiempo_acumulado_seg > 0
            ):
                registro.tiempo_empleado_min = max(
                    1, int(round(registro.tiempo_acumulado_seg / 60.0))
                )

    for field, value in changes.items():
        setattr(registro, field, value)

    db.commit()
    return get_bitacora_or_404(db, registro.id)


def iniciar_bitacora(db: Session, bitacora_id: int, actor: Usuario) -> BitacoraMantenimiento:
    registro = get_bitacora_or_404(db, bitacora_id)
    _check_bitacora_edit_permission(registro, actor)
    if registro.estado == EstadoTarea.COMPLETADA:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El registro ya se encuentra COMPLETADO.",
        )
    registro.estado = EstadoTarea.EN_PROCESO
    registro.en_pausa = False
    if registro.inicio_tramo_at is None:
        registro.inicio_tramo_at = datetime.now(timezone.utc)
    db.commit()
    return get_bitacora_or_404(db, registro.id)


def pausar_bitacora(db: Session, bitacora_id: int, actor: Usuario) -> BitacoraMantenimiento:
    registro = get_bitacora_or_404(db, bitacora_id)
    _check_bitacora_edit_permission(registro, actor)
    if registro.estado != EstadoTarea.EN_PROCESO:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Solo se puede pausar un registro EN_PROCESO.",
        )
    if registro.en_pausa:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El temporizador ya se encuentra en pausa.",
        )
    now = datetime.now(timezone.utc)
    if registro.inicio_tramo_at is not None:
        delta = int((now - registro.inicio_tramo_at).total_seconds())
        if delta > 0:
            registro.tiempo_acumulado_seg += delta
    registro.inicio_tramo_at = None
    registro.en_pausa = True
    db.commit()
    return get_bitacora_or_404(db, registro.id)


def reanudar_bitacora(db: Session, bitacora_id: int, actor: Usuario) -> BitacoraMantenimiento:
    registro = get_bitacora_or_404(db, bitacora_id)
    _check_bitacora_edit_permission(registro, actor)
    if registro.estado != EstadoTarea.EN_PROCESO or not registro.en_pausa:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Solo se puede reanudar un registro EN_PROCESO que esté en pausa.",
        )
    registro.en_pausa = False
    registro.inicio_tramo_at = datetime.now(timezone.utc)
    db.commit()
    return get_bitacora_or_404(db, registro.id)


def completar_bitacora(db: Session, bitacora_id: int, actor: Usuario) -> BitacoraMantenimiento:
    registro = get_bitacora_or_404(db, bitacora_id)
    _check_bitacora_edit_permission(registro, actor)
    if not registro.evidencias:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Debes subir o tomar por lo menos una fotografía antes de marcar este registro como COMPLETADA.",
        )
    now = datetime.now(timezone.utc)
    if registro.inicio_tramo_at is not None and not registro.en_pausa:
        delta = int((now - registro.inicio_tramo_at).total_seconds())
        if delta > 0:
            registro.tiempo_acumulado_seg += delta
    registro.inicio_tramo_at = None
    registro.en_pausa = False
    registro.estado = EstadoTarea.COMPLETADA
    if registro.fecha_fin is None:
        registro.fecha_fin = date.today()
    if registro.tiempo_empleado_min is None and registro.tiempo_acumulado_seg > 0:
        registro.tiempo_empleado_min = max(1, int(round(registro.tiempo_acumulado_seg / 60.0)))
    db.commit()
    return get_bitacora_or_404(db, registro.id)


def delete_bitacora(
    db: Session,
    bitacora_id: int,
    actor: Usuario,
) -> None:
    registro = get_bitacora_or_404(db, bitacora_id)
    if actor.rol not in (RolUsuario.SUPERADMIN, RolUsuario.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo ADMIN o SUPERADMIN pueden eliminar registros de bitácora.",
        )
    if registro.ot_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"No se puede eliminar el registro de bitácora id={registro.id} porque ya "
                f"está enlazado a la Orden de Trabajo id={registro.ot_id}."
            ),
        )

    keys_to_delete = [ev.foto_url for ev in registro.evidencias]
    db.delete(registro)
    db.commit()
    for key in keys_to_delete:
        try:
            storage_service.delete_file(key)
        except Exception:
            pass


# =========================================================
# EVIDENCIAS RÁPIDAS EN MINIO (PREFIJO bitacora/)
# =========================================================
def upload_bitacora_evidencia(
    db: Session,
    bitacora_id: int,
    file_bytes: bytes,
    filename: str,
    content_type: str,
    observacion: str | None,
    actor: Usuario,
) -> BitacoraEvidenciaResponse:
    registro = get_bitacora_or_404(db, bitacora_id)
    _check_bitacora_edit_permission(registro, actor)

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
        prefix="bitacora",
        content_type=normalized_ct,
    )

    clean_obs = observacion.strip() if observacion and observacion.strip() else None
    evidencia = BitacoraEvidencia(
        bitacora_id=registro.id,
        observacion=clean_obs,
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
        select(BitacoraEvidencia)
        .options(joinedload(BitacoraEvidencia.subido_por))
        .where(BitacoraEvidencia.id == evidencia.id)
    )
    return serialize_bitacora_evidencia(loaded_ev)


def delete_bitacora_evidencia(
    db: Session,
    bitacora_id: int,
    evidencia_id: int,
    actor: Usuario,
) -> None:
    registro = get_bitacora_or_404(db, bitacora_id)
    _check_bitacora_edit_permission(registro, actor)

    evidencia = db.scalar(
        select(BitacoraEvidencia).where(
            BitacoraEvidencia.id == evidencia_id,
            BitacoraEvidencia.bitacora_id == registro.id,
        )
    )
    if evidencia is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Evidencia id={evidencia_id} no encontrada en el registro de bitácora #{registro.id}.",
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
# ESCALAMIENTO A ORDEN DE TRABAJO FORMAL
# =========================================================
def escalar_bitacora_a_ot(
    db: Session,
    bitacora_id: int,
    data: BitacoraGenerarOTRequest,
    actor: Usuario,
) -> tuple[BitacoraMantenimiento, list[WsNotification]]:
    """Crea una OT formal correlativa a partir del registro de bitácora y enlaza su ot_id."""
    registro = get_bitacora_or_404(db, bitacora_id)
    _check_bitacora_edit_permission(registro, actor)

    if registro.ot_id is not None:
        codigo_existente = (
            registro.orden_trabajo.codigo_ot if registro.orden_trabajo else f"id={registro.ot_id}"
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Este registro de bitácora ya fue escalado a la Orden de Trabajo '{codigo_existente}'.",
        )

    default_resp_id = data.realizado_por_id
    if default_resp_id is None:
        if registro.responsables:
            default_resp_id = registro.responsables[0].id
        elif actor.rol == RolUsuario.TECNICO:
            default_resp_id = actor.id

    checklist_items = list(data.checklist_items)
    if not checklist_items:
        base_desc = registro.descripcion_hallazgo or registro.actividad_realizada
        checklist_items = [
            OTChecklistItemCreate(
                descripcion_tarea=f"Corrección de hallazgo (Bitácora #{registro.id}): {base_desc}",
                observacion=registro.observaciones,
            )
        ]

    ot_payload = OrdenTrabajoCreate(
        activo_id=registro.activo_id,
        area_zona=data.area_zona or registro.equipo_texto,
        unidad_ref=registro.unidad_ref,
        cantidad_unidades=data.cantidad_unidades,
        tipo_mantenimiento=registro.tipo_mantenimiento,
        fecha_emision=date.today(),
        reporte_trabajo=registro.actividad_realizada,
        observaciones_mtto=registro.descripcion_hallazgo or registro.observaciones,
        realizado_por_id=default_resp_id,
        checklist_items=checklist_items,
    )

    nueva_ot, ot_notifications = ot_service.create_orden_trabajo(
        db=db,
        data=ot_payload,
        actor=actor,
        commit=False,
    )

    registro.ot_id = nueva_ot.id
    if registro.estado == EstadoTarea.PENDIENTE:
        registro.estado = EstadoTarea.EN_PROCESO

    db.commit()
    loaded = get_bitacora_or_404(db, registro.id)

    notifications = list(ot_notifications)
    ws_payload = _build_bitacora_ws_payload("bitacora.escalada_ot", loaded, actor)
    notifications.append(
        WsNotification(
            target_user_ids=None,
            target_role=RolUsuario.ADMIN.value,
            payload=ws_payload,
        )
    )
    return loaded, notifications
