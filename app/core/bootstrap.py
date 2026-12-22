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
                "ADD COLUMN IF NOT EXISTS firma_verificado_img TEXT"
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
                "ADD COLUMN IF NOT EXISTS en_pausa BOOLEAN NOT NULL DEFAULT FALSE"
            )
        )

    seed_initial_users_if_empty(engine)
