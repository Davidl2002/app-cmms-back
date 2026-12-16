import math
import re
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import Select, func, not_, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.modules.activos.models import (
    Activo,
    CategoriaActivo,
    EstadoActivo,
    NivelCriticidad,
    PlanMaestroTarea,
    TipoMantenimiento,
    Ubicacion,
)
from app.modules.activos.schemas import (
    ActivoCreate,
    ActivoUpdate,
    CategoriaActivoCreate,
    CategoriaActivoUpdate,
    GrupoOtResumenResponse,
    PlanMaestroTareaCreate,
    PlanMaestroTareaUpdate,
    UbicacionCreate,
    UbicacionUpdate,
)

INVALID_GRUPO_OT_VALUES = ("NaN", "nan", "None", "NULL", "")


def _paginate(
    db: Session,
    stmt: Select[Any],
    count_stmt: Select[Any],
    page: int,
    page_size: int,
) -> dict[str, Any]:
    total = int(db.scalar(count_stmt) or 0)
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    offset = (page - 1) * page_size
    items = list(db.scalars(stmt.offset(offset).limit(page_size)).all())
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


# =========================================================
# UBICACIONES
# =========================================================
def list_ubicaciones(
    db: Session,
    page: int = 1,
    page_size: int = 50,
    area_madre: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    filters = []
    if area_madre and area_madre.strip():
        filters.append(func.upper(Ubicacion.area_madre) == area_madre.strip().upper())
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Ubicacion.codigo.ilike(pattern),
                Ubicacion.nombre.ilike(pattern),
                Ubicacion.area_madre.ilike(pattern),
            )
        )

    stmt = select(Ubicacion).where(*filters).order_by(Ubicacion.codigo.asc())
    count_stmt = select(func.count()).select_from(Ubicacion).where(*filters)
    return _paginate(db, stmt, count_stmt, page=page, page_size=page_size)


def get_ubicacion_or_404(db: Session, codigo: str) -> Ubicacion:
    ubicacion = db.get(Ubicacion, codigo.strip().upper())
    if ubicacion is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ubicación '{codigo.upper()}' no encontrada.",
        )
    return ubicacion


def create_ubicacion(db: Session, data: UbicacionCreate) -> Ubicacion:
    if db.get(Ubicacion, data.codigo) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe una ubicación con el código '{data.codigo}'.",
        )
    ubicacion = Ubicacion(**data.model_dump())
    db.add(ubicacion)
    db.commit()
    db.refresh(ubicacion)
    return ubicacion


def update_ubicacion(db: Session, codigo: str, data: UbicacionUpdate) -> Ubicacion:
    ubicacion = get_ubicacion_or_404(db, codigo)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(ubicacion, field, value)
    db.commit()
    db.refresh(ubicacion)
    return ubicacion


def delete_ubicacion(db: Session, codigo: str) -> None:
    ubicacion = get_ubicacion_or_404(db, codigo)
    try:
        db.delete(ubicacion)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No se puede eliminar la ubicación '{ubicacion.codigo}' porque tiene activos asociados.",
        )


# =========================================================
# CATEGORÍAS DE ACTIVO
# =========================================================
def list_categorias_activo(
    db: Session,
    page: int = 1,
    page_size: int = 50,
    q: str | None = None,
) -> dict[str, Any]:
    filters = []
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                CategoriaActivo.codigo.ilike(pattern),
                CategoriaActivo.nombre.ilike(pattern),
            )
        )

    stmt = select(CategoriaActivo).where(*filters).order_by(CategoriaActivo.codigo.asc())
    count_stmt = select(func.count()).select_from(CategoriaActivo).where(*filters)
    return _paginate(db, stmt, count_stmt, page=page, page_size=page_size)


def get_categoria_or_404(db: Session, codigo: str) -> CategoriaActivo:
    categoria = db.get(CategoriaActivo, codigo.strip().upper())
    if categoria is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Categoría de activo '{codigo.upper()}' no encontrada.",
        )
    return categoria


def create_categoria_activo(db: Session, data: CategoriaActivoCreate) -> CategoriaActivo:
    if db.get(CategoriaActivo, data.codigo) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe una categoría con el código '{data.codigo}'.",
        )
    categoria = CategoriaActivo(**data.model_dump())
    db.add(categoria)
    db.commit()
    db.refresh(categoria)
    return categoria


def update_categoria_activo(
    db: Session,
    codigo: str,
    data: CategoriaActivoUpdate,
) -> CategoriaActivo:
    categoria = get_categoria_or_404(db, codigo)
    categoria.nombre = data.nombre
    db.commit()
    db.refresh(categoria)
    return categoria


def delete_categoria_activo(db: Session, codigo: str) -> None:
    categoria = get_categoria_or_404(db, codigo)
    try:
        db.delete(categoria)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No se puede eliminar la categoría '{categoria.codigo}' porque tiene activos asociados.",
        )


# =========================================================
# ACTIVOS Y EQUIPOS
# =========================================================
def _validate_activo_references(
    db: Session,
    codigo_activo: str | None = None,
    categoria_codigo: str | None = None,
    ubicacion_codigo: str | None = None,
    exclude_id: int | None = None,
) -> None:
    if codigo_activo is not None:
        stmt = select(Activo).where(func.upper(Activo.codigo_activo) == codigo_activo.upper())
        if exclude_id is not None:
            stmt = stmt.where(Activo.id != exclude_id)
        if db.scalar(stmt) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ya existe un activo registrado con el código '{codigo_activo}'.",
            )

    if categoria_codigo is not None and db.get(CategoriaActivo, categoria_codigo) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"La categoría '{categoria_codigo}' no existe.",
        )

    if ubicacion_codigo is not None and db.get(Ubicacion, ubicacion_codigo) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"La ubicación '{ubicacion_codigo}' no existe.",
        )


def list_activos(
    db: Session,
    page: int = 1,
    page_size: int = 25,
    ubicacion_codigo: str | None = None,
    categoria_codigo: str | None = None,
    criticidad: NivelCriticidad | None = None,
    estado: EstadoActivo | None = None,
    es_grupo: bool | None = None,
    tipo_activo: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    filters = []
    if ubicacion_codigo and ubicacion_codigo.strip():
        filters.append(func.upper(Activo.ubicacion_codigo) == ubicacion_codigo.strip().upper())
    if categoria_codigo and categoria_codigo.strip():
        filters.append(func.upper(Activo.categoria_codigo) == categoria_codigo.strip().upper())
    if criticidad is not None:
        filters.append(Activo.criticidad == criticidad)
    if estado is not None:
        filters.append(Activo.estado == estado)
    if es_grupo is not None:
        filters.append(Activo.es_grupo.is_(es_grupo))
    if tipo_activo and tipo_activo.strip():
        filters.append(func.upper(Activo.tipo_activo) == tipo_activo.strip().upper())
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Activo.codigo_activo.ilike(pattern),
                Activo.nombre.ilike(pattern),
                Activo.marca.ilike(pattern),
                Activo.modelo.ilike(pattern),
                Activo.serie.ilike(pattern),
            )
        )

    stmt = (
        select(Activo)
        .options(joinedload(Activo.ubicacion), joinedload(Activo.categoria))
        .where(*filters)
        .order_by(Activo.id.asc())
    )
    count_stmt = select(func.count()).select_from(Activo).where(*filters)
    return _paginate(db, stmt, count_stmt, page=page, page_size=page_size)


def get_activo_or_404(db: Session, activo_id: int) -> Activo:
    stmt = (
        select(Activo)
        .options(joinedload(Activo.ubicacion), joinedload(Activo.categoria))
        .where(Activo.id == activo_id)
    )
    activo = db.scalar(stmt)
    if activo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Activo con id {activo_id} no encontrado.",
        )
    return activo


def _generate_next_codigo_activo(db: Session, categoria_codigo: str | None) -> str:
    """Autogenera códigos AF-<CAT>-NNNN secuenciales de forma segura ante concurrencia."""
    db.execute(text("SELECT pg_advisory_xact_lock(200001)"))
    cat = (categoria_codigo or "EQ").strip().upper() or "EQ"
    prefix = f"AF-{cat}-"
    existing_codes = db.scalars(
        select(Activo.codigo_activo).where(Activo.codigo_activo.ilike(f"{prefix}%"))
    ).all()
    max_num = 0
    for code in existing_codes:
        m = re.search(r"(\d+)$", code or "")
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"{prefix}{max_num + 1:04d}"


def create_activo(db: Session, data: ActivoCreate) -> Activo:
    payload = data.model_dump()
    if not payload.get("codigo_activo"):
        payload["codigo_activo"] = _generate_next_codigo_activo(db, data.categoria_codigo)

    _validate_activo_references(
        db,
        codigo_activo=payload["codigo_activo"],
        categoria_codigo=data.categoria_codigo,
        ubicacion_codigo=data.ubicacion_codigo,
    )
    activo = Activo(**payload)
    db.add(activo)
    db.commit()
    return get_activo_or_404(db, activo.id)


def update_activo(db: Session, activo_id: int, data: ActivoUpdate) -> Activo:
    activo = get_activo_or_404(db, activo_id)
    changes = data.model_dump(exclude_unset=True)

    _validate_activo_references(
        db,
        codigo_activo=changes.get("codigo_activo"),
        categoria_codigo=changes.get("categoria_codigo"),
        ubicacion_codigo=changes.get("ubicacion_codigo"),
        exclude_id=activo.id,
    )

    # Coherencia entre es_grupo y cantidad_total en actualizaciones parciales
    final_es_grupo = changes.get("es_grupo", activo.es_grupo)
    if "es_grupo" in changes and not final_es_grupo and "cantidad_total" not in changes:
        changes["cantidad_total"] = 1
    final_cantidad = changes.get("cantidad_total", activo.cantidad_total)

    if not final_es_grupo and final_cantidad != 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Para activos individuales (es_grupo=false), cantidad_total debe ser 1.",
        )

    for field, value in changes.items():
        setattr(activo, field, value)

    db.commit()
    return get_activo_or_404(db, activo.id)


def delete_activo(db: Session, activo_id: int) -> None:
    activo = get_activo_or_404(db, activo_id)
    try:
        db.delete(activo)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"No se puede eliminar el activo '{activo.codigo_activo}' porque tiene tareas del "
                "Plan Maestro o registros históricos asociados. Cambia su estado a 'FUERA DE SERVICIO'."
            ),
        )


# =========================================================
# PLAN MAESTRO DE TAREAS
# =========================================================
def _validate_plan_maestro_refs(
    db: Session,
    codigo_tarea: str | None = None,
    activo_id: int | None = None,
    exclude_id: int | None = None,
) -> None:
    if codigo_tarea is not None:
        stmt = select(PlanMaestroTarea).where(
            func.upper(PlanMaestroTarea.codigo_tarea) == codigo_tarea.upper()
        )
        if exclude_id is not None:
            stmt = stmt.where(PlanMaestroTarea.id != exclude_id)
        if db.scalar(stmt) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ya existe una tarea en el Plan Maestro con el código '{codigo_tarea}'.",
            )

    if activo_id is not None and db.get(Activo, activo_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El activo con id {activo_id} no existe.",
        )


def list_plan_maestro(
    db: Session,
    page: int = 1,
    page_size: int = 25,
    activo_id: int | None = None,
    codigo_activo: str | None = None,
    ubicacion_codigo: str | None = None,
    especialidad: str | None = None,
    frecuencia: str | None = None,
    grupo_ot: str | None = None,
    solo_con_grupo_ot: bool | None = None,
    tipo_mantenimiento: TipoMantenimiento | None = None,
    estado: str | None = None,
    requiere_equipo_parado: bool | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    filters = []
    needs_activo_join = any(
        [
            bool(codigo_activo and codigo_activo.strip()),
            bool(ubicacion_codigo and ubicacion_codigo.strip()),
            bool(q and q.strip()),
        ]
    )

    if activo_id is not None:
        filters.append(PlanMaestroTarea.activo_id == activo_id)
    if codigo_activo and codigo_activo.strip():
        filters.append(func.upper(Activo.codigo_activo) == codigo_activo.strip().upper())
    if ubicacion_codigo and ubicacion_codigo.strip():
        filters.append(func.upper(Activo.ubicacion_codigo) == ubicacion_codigo.strip().upper())
    if especialidad and especialidad.strip():
        filters.append(func.upper(PlanMaestroTarea.especialidad) == especialidad.strip().upper())
    if frecuencia and frecuencia.strip():
        filters.append(func.upper(PlanMaestroTarea.frecuencia) == frecuencia.strip().upper())
    if grupo_ot and grupo_ot.strip():
        filters.append(func.upper(PlanMaestroTarea.grupo_ot) == grupo_ot.strip().upper())
        filters.append(not_(PlanMaestroTarea.grupo_ot.in_(INVALID_GRUPO_OT_VALUES)))
    if solo_con_grupo_ot is True:
        filters.append(PlanMaestroTarea.grupo_ot.is_not(None))
        filters.append(not_(PlanMaestroTarea.grupo_ot.in_(INVALID_GRUPO_OT_VALUES)))
    elif solo_con_grupo_ot is False:
        filters.append(
            or_(
                PlanMaestroTarea.grupo_ot.is_(None),
                PlanMaestroTarea.grupo_ot.in_(INVALID_GRUPO_OT_VALUES),
            )
        )
    if tipo_mantenimiento is not None:
        filters.append(PlanMaestroTarea.tipo_mantenimiento == tipo_mantenimiento)
    if estado and estado.strip():
        filters.append(func.upper(PlanMaestroTarea.estado) == estado.strip().upper())
    if requiere_equipo_parado is not None:
        filters.append(PlanMaestroTarea.requiere_equipo_parado.is_(requiere_equipo_parado))
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                PlanMaestroTarea.codigo_tarea.ilike(pattern),
                PlanMaestroTarea.actividad.ilike(pattern),
                PlanMaestroTarea.grupo_ot.ilike(pattern),
                Activo.codigo_activo.ilike(pattern),
                Activo.nombre.ilike(pattern),
            )
        )

    stmt = select(PlanMaestroTarea).options(joinedload(PlanMaestroTarea.activo))
    count_stmt = select(func.count()).select_from(PlanMaestroTarea)
    if needs_activo_join:
        stmt = stmt.join(PlanMaestroTarea.activo)
        count_stmt = count_stmt.join(PlanMaestroTarea.activo)

    stmt = stmt.where(*filters).order_by(PlanMaestroTarea.id.asc())
    count_stmt = count_stmt.where(*filters)
    return _paginate(db, stmt, count_stmt, page=page, page_size=page_size)


def list_grupos_ot(db: Session, activo_id: int | None = None) -> list[GrupoOtResumenResponse]:
    """Lista los códigos grupo_ot válidos (excluyendo NULL y 'NaN') con conteo de actividades."""
    filters = [
        PlanMaestroTarea.grupo_ot.is_not(None),
        not_(PlanMaestroTarea.grupo_ot.in_(INVALID_GRUPO_OT_VALUES)),
    ]
    if activo_id is not None:
        filters.append(PlanMaestroTarea.activo_id == activo_id)

    stmt = (
        select(
            PlanMaestroTarea.grupo_ot,
            PlanMaestroTarea.activo_id,
            Activo.codigo_activo,
            Activo.nombre,
            func.min(PlanMaestroTarea.frecuencia).label("frecuencia"),
            func.count(PlanMaestroTarea.id).label("total_tareas"),
        )
        .join(PlanMaestroTarea.activo)
        .where(*filters)
        .group_by(
            PlanMaestroTarea.grupo_ot,
            PlanMaestroTarea.activo_id,
            Activo.codigo_activo,
            Activo.nombre,
        )
        .order_by(PlanMaestroTarea.grupo_ot.asc())
    )
    rows = db.execute(stmt).all()
    return [
        GrupoOtResumenResponse(
            grupo_ot=row.grupo_ot,
            activo_id=row.activo_id,
            codigo_activo=row.codigo_activo,
            activo_nombre=row.nombre,
            frecuencia=row.frecuencia,
            total_tareas=int(row.total_tareas),
        )
        for row in rows
    ]


def get_plan_maestro_or_404(db: Session, tarea_id: int) -> PlanMaestroTarea:
    stmt = (
        select(PlanMaestroTarea)
        .options(joinedload(PlanMaestroTarea.activo))
        .where(PlanMaestroTarea.id == tarea_id)
    )
    tarea = db.scalar(stmt)
    if tarea is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tarea del Plan Maestro con id {tarea_id} no encontrada.",
        )
    return tarea


def _generate_next_codigo_pm(db: Session) -> str:
    """Autogenera códigos PM-NNN secuenciales para tareas del Plan Maestro."""
    db.execute(text("SELECT pg_advisory_xact_lock(200002)"))
    existing_codes = db.scalars(
        select(PlanMaestroTarea.codigo_tarea).where(PlanMaestroTarea.codigo_tarea.ilike("PM-%"))
    ).all()
    max_num = 0
    for code in existing_codes:
        m = re.search(r"(\d+)$", code or "")
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"PM-{max_num + 1:03d}"


def create_plan_maestro_tarea(db: Session, data: PlanMaestroTareaCreate) -> PlanMaestroTarea:
    payload = data.model_dump()
    if not payload.get("codigo_tarea"):
        payload["codigo_tarea"] = _generate_next_codigo_pm(db)

    _validate_plan_maestro_refs(
        db,
        codigo_tarea=payload["codigo_tarea"],
        activo_id=data.activo_id,
    )
    tarea = PlanMaestroTarea(**payload)
    db.add(tarea)
    db.commit()
    return get_plan_maestro_or_404(db, tarea.id)


def update_plan_maestro_tarea(
    db: Session,
    tarea_id: int,
    data: PlanMaestroTareaUpdate,
) -> PlanMaestroTarea:
    tarea = get_plan_maestro_or_404(db, tarea_id)
    changes = data.model_dump(exclude_unset=True)

    _validate_plan_maestro_refs(
        db,
        codigo_tarea=changes.get("codigo_tarea"),
        activo_id=changes.get("activo_id"),
        exclude_id=tarea.id,
    )

    for field, value in changes.items():
        setattr(tarea, field, value)

    db.commit()
    return get_plan_maestro_or_404(db, tarea.id)


def delete_plan_maestro_tarea(db: Session, tarea_id: int) -> None:
    tarea = get_plan_maestro_or_404(db, tarea_id)
    try:
        db.delete(tarea)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"No se puede eliminar la tarea '{tarea.codigo_tarea}' porque ya está vinculada "
                "a planificaciones semanales u órdenes de trabajo."
            ),
        )
