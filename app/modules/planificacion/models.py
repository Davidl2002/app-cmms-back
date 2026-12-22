from datetime import date, datetime
import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.modules.activos.models import Activo, PlanMaestroTarea
from app.modules.auth.models import Usuario


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [str(member.value) for member in enum_cls]


class EstadoTarea(str, enum.Enum):
    PENDIENTE = "PENDIENTE"
    EN_PROCESO = "EN_PROCESO"
    COMPLETADA = "COMPLETADA"
    REPROGRAMADA = "REPROGRAMADA"
    CANCELADA = "CANCELADA"


planificacion_tarea_responsables = Table(
    "planificacion_tarea_responsables",
    Base.metadata,
    Column(
        "planificacion_tarea_id",
        Integer,
        ForeignKey("planificacion_tareas.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "usuario_id",
        Integer,
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
        primary_key=True,
    ),
)


class PlanificacionSemanal(Base):
    __tablename__ = "planificaciones_semanales"
    __table_args__ = (
        UniqueConstraint(
            "anio",
            "numero_semana",
            name="planificaciones_semanales_anio_numero_semana_key",
        ),
        CheckConstraint(
            "numero_semana >= 1 AND numero_semana <= 53",
            name="planificaciones_semanales_numero_semana_check",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    anio: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    numero_semana: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    fecha_inicio: Mapped[date] = mapped_column(Date, nullable=False)
    fecha_fin: Mapped[date] = mapped_column(Date, nullable=False)
    creado_por_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("usuarios.id"),
        nullable=False,
    )
    observaciones: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    creado_por: Mapped[Usuario] = relationship("Usuario", foreign_keys=[creado_por_id])
    tareas: Mapped[list["PlanificacionTarea"]] = relationship(
        "PlanificacionTarea",
        back_populates="planificacion",
        cascade="all, delete-orphan",
        order_by="PlanificacionTarea.fecha_programada.asc(), PlanificacionTarea.id.asc()",
    )


class PlanificacionTarea(Base):
    __tablename__ = "planificacion_tareas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    planificacion_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("planificaciones_semanales.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan_maestro_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("plan_maestro_tareas.id"),
        nullable=True,
    )
    activo_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("activos.id"),
        nullable=True,
    )
    area_equipo_texto: Mapped[str | None] = mapped_column(String(150), nullable=True)
    fecha_programada: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    actividad: Mapped[str] = mapped_column(Text, nullable=False)
    tiempo_estimado_min: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=60,
        server_default=text("60"),
    )
    frecuencia: Mapped[str | None] = mapped_column(String(30), nullable=True)
    estado: Mapped[EstadoTarea] = mapped_column(
        SAEnum(
            EstadoTarea,
            name="estado_tarea",
            create_type=False,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=EstadoTarea.PENDIENTE,
        server_default=text("'PENDIENTE'::estado_tarea"),
    )
    unidad_ref: Mapped[str | None] = mapped_column(String(50), nullable=True)
    cantidad_unidades: Mapped[int | None] = mapped_column(Integer, nullable=True)
    apoyo_externo: Mapped[str | None] = mapped_column(String(150), nullable=True)
    tiempo_acumulado_seg: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    inicio_tramo_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    en_pausa: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    planificacion: Mapped[PlanificacionSemanal] = relationship(
        "PlanificacionSemanal",
        back_populates="tareas",
    )
    plan_maestro: Mapped[PlanMaestroTarea | None] = relationship("PlanMaestroTarea")
    activo: Mapped[Activo | None] = relationship("Activo")
    responsables: Mapped[list[Usuario]] = relationship(
        "Usuario",
        secondary=planificacion_tarea_responsables,
        order_by="Usuario.codigo_tecnico.asc().nulls_last(), Usuario.nombre_completo.asc()",
    )
