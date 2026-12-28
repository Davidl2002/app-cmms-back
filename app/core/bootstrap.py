import logging

from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.core.security import get_password_hash

# Importar todos los módulos de modelos para registrar sus tablas en Base.metadata
import app.modules.activos.models  # noqa: F401
import app.modules.auth.models  # noqa: F401
import app.modules.bitacora.models  # noqa: F401
import app.modules.notificaciones.models  # noqa: F401
import app.modules.ordenes_trabajo.models  # noqa: F401
import app.modules.planificacion.models  # noqa: F401
from app.modules.auth.models import RolUsuario, Usuario

logger = logging.getLogger(__name__)

PG_ENUM_DEFINITIONS: dict[str, tuple[str, ...]] = {
    "estado_activo": ("OPERATIVO", "FUERA DE SERVICIO", "MANTENIMIENTO"),
    "estado_ot": ("ABIERTA", "EN_PROCESO", "PENDIENTE_APROBACION", "CERRADA"),
    "estado_tarea": ("PENDIENTE", "EN_PROCESO", "COMPLETADA", "REPROGRAMADA", "CANCELADA"),
    "nivel_criticidad": ("A", "B", "C"),
    "prioridad_tarea": ("ALTA", "MEDIA", "BAJA"),
    "rol_usuario": ("SUPERADMIN", "ADMIN", "TECNICO", "VERIFICADOR"),
    "tipo_mantenimiento": ("PREVENTIVO", "CORRECTIVO", "TEMPORAL", "OTRO"),
}


def ensure_pg_enums(engine: Engine) -> None:
    """Crea los tipos ENUM de PostgreSQL si aún no existen en la base de datos."""
    with engine.begin() as conn:
        for enum_name, values in PG_ENUM_DEFINITIONS.items():
            literals = ", ".join(f"'{v}'" for v in values)
            conn.execute(
                text(
                    f"DO $$ BEGIN "
                    f"CREATE TYPE {enum_name} AS ENUM ({literals}); "
                    f"EXCEPTION WHEN duplicate_object THEN null; "
                    f"END $$;"
                )
            )


def seed_initial_users_if_empty(engine: Engine) -> None:
    """Siembra usuarios iniciales solo cuando la tabla usuarios está completamente vacía."""
    with Session(bind=engine) as db:
        total = int(db.scalar(select(func.count()).select_from(Usuario)) or 0)
        if total > 0:
            return

        initial_users = [
            Usuario(
                codigo_tecnico=None,
                nombre_completo="Superadmin Sistemas",
                email="superadmin@andesfoods.ec",
                password_hash=get_password_hash("SuperAdmin2026!"),
                rol=RolUsuario.SUPERADMIN,
                especialidad="Sistemas",
                activo=True,
            ),
            Usuario(
                codigo_tecnico=None,
                nombre_completo="Jefe de Mantenimiento",
                email="admin.mtto@andesfoods.ec",
                password_hash=get_password_hash("AdminMtto2026!"),
                rol=RolUsuario.ADMIN,
                especialidad="Jefatura Mantenimiento",
                activo=True,
            ),
            Usuario(
                codigo_tecnico="T1",
                nombre_completo="Técnico Pruebas",
                email="tecnico.pruebas@andesfoods.ec",
                password_hash=get_password_hash("Tecnico2026!"),
                rol=RolUsuario.TECNICO,
                especialidad="Electromecánico",
                activo=True,
            ),
        ]
        db.add_all(initial_users)
        db.commit()
        logger.info("Usuarios iniciales sembrados automáticamente en base de datos vacía.")


def bootstrap_database(engine: Engine) -> None:
    """Inicializa ENUMs, todas las tablas del esquema y usuarios base si la BD está vacía."""
    ensure_pg_enums(engine)
    Base.metadata.create_all(bind=engine)

    with engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE ordenes_trabajo "
                "ADD COLUMN IF NOT EXISTS firma_realizado_img TEXT, "
                "ADD COLUMN IF NOT EXISTS firma_aprobado_img TEXT, "
                "ADD COLUMN IF NOT EXISTS firma_verificado_img TEXT, "
                "ADD COLUMN IF NOT EXISTS conciliacion_piezas JSONB"
            )
        )
        conn.execute(
            text(
                "ALTER TABLE ot_tareas_checklist "
                "ADD COLUMN IF NOT EXISTS planificacion_tarea_id INTEGER "
                "REFERENCES planificacion_tareas(id) ON DELETE SET NULL"
            )
        )
        conn.execute(
            text(
                "ALTER TABLE bitacora_mantenimiento "
                "ADD COLUMN IF NOT EXISTS tiempo_acumulado_seg INTEGER NOT NULL DEFAULT 0, "
                "ADD COLUMN IF NOT EXISTS inicio_tramo_at TIMESTAMPTZ, "
                "ADD COLUMN IF NOT EXISTS en_pausa BOOLEAN NOT NULL DEFAULT FALSE, "
                "ADD COLUMN IF NOT EXISTS planificacion_tarea_id INTEGER UNIQUE REFERENCES planificacion_tareas(id) ON DELETE CASCADE"
            )
        )
        conn.execute(
            text(
                "ALTER TABLE planificacion_tareas "
                "ADD COLUMN IF NOT EXISTS tipo_mantenimiento tipo_mantenimiento NOT NULL DEFAULT 'PREVENTIVO'::tipo_mantenimiento, "
                "ADD COLUMN IF NOT EXISTS prioridad prioridad_tarea NOT NULL DEFAULT 'MEDIA'::prioridad_tarea, "
                "ADD COLUMN IF NOT EXISTS hora_inicio TIME, "
                "ADD COLUMN IF NOT EXISTS hora_fin TIME, "
                "ADD COLUMN IF NOT EXISTS primer_responsable_id INTEGER REFERENCES usuarios(id) ON DELETE SET NULL, "
                "ADD COLUMN IF NOT EXISTS evidencia_observacion TEXT, "
                "ADD COLUMN IF NOT EXISTS evidencia_actualizada_por_id INTEGER REFERENCES usuarios(id) ON DELETE SET NULL, "
                "ADD COLUMN IF NOT EXISTS evidencia_actualizada_at TIMESTAMPTZ, "
                "ADD COLUMN IF NOT EXISTS firma_tecnico_img TEXT, "
                "ADD COLUMN IF NOT EXISTS firmado_por_id INTEGER REFERENCES usuarios(id) ON DELETE SET NULL, "
                "ADD COLUMN IF NOT EXISTS firmado_at TIMESTAMPTZ, "
                "ADD COLUMN IF NOT EXISTS conciliacion_piezas JSONB"
            )
        )

    seed_initial_users_if_empty(engine)
    sync_existing_tareas_to_bitacora(engine)


def sync_existing_tareas_to_bitacora(engine: Engine) -> None:
    """Sincroniza tareas planificadas/manuales existentes hacia bitacora_mantenimiento si aún no tienen espejo."""
    from sqlalchemy.orm import selectinload
    from app.modules.bitacora.models import BitacoraEvidencia, BitacoraMantenimiento, PrioridadTarea
    from app.modules.planificacion.models import EstadoTarea, PlanificacionTarea

    with Session(bind=engine) as db:
        existing_tarea_ids = set(
            db.scalars(
                select(BitacoraMantenimiento.planificacion_tarea_id).where(
                    BitacoraMantenimiento.planificacion_tarea_id.is_not(None)
                )
            ).all()
        )
        tareas = list(
            db.scalars(
                select(PlanificacionTarea)
                .options(
                    selectinload(PlanificacionTarea.responsables),
                    selectinload(PlanificacionTarea.evidencias),
                    selectinload(PlanificacionTarea.planificacion),
                )
                .where(
                    PlanificacionTarea.id.notin_(existing_tarea_ids)
                    if existing_tarea_ids
                    else True
                )
            ).all()
        )
        if not tareas:
            return

        fallback_user = db.scalar(select(Usuario.id).order_by(Usuario.id.asc()))
        if fallback_user is None:
            return

        for t in tareas:
            iso_year, iso_week, _ = t.fecha_programada.isocalendar()
            reg_por = (
                t.primer_responsable_id
                or (t.responsables[0].id if t.responsables else None)
                or (t.planificacion.creado_por_id if t.planificacion else None)
                or fallback_user
            )
            bit = BitacoraMantenimiento(
                planificacion_tarea_id=t.id,
                anio=iso_year,
                numero_semana=iso_week,
                activo_id=t.activo_id,
                equipo_texto=t.area_equipo_texto,
                unidad_ref=t.unidad_ref,
                actividad_realizada=t.actividad,
                estado=t.estado,
                tipo_mantenimiento=t.tipo_mantenimiento,
                prioridad=PrioridadTarea.MEDIA,
                fecha_inicio=t.fecha_programada,
                fecha_fin=t.fecha_programada if t.estado == EstadoTarea.COMPLETADA else None,
                tiempo_acumulado_seg=t.tiempo_acumulado_seg,
                inicio_tramo_at=t.inicio_tramo_at,
                en_pausa=t.en_pausa,
                observaciones=t.evidencia_observacion,
                registrado_por_id=reg_por,
                responsables=list(t.responsables),
            )
            db.add(bit)
            db.flush()
            for ev in t.evidencias or []:
                db.add(
                    BitacoraEvidencia(
                        bitacora_id=bit.id,
                        observacion=t.evidencia_observacion,
                        foto_url=ev.foto_url,
                        subido_por_id=ev.subido_por_id,
                    )
                )
        db.commit()
