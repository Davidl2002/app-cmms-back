from datetime import date, datetime, time
import enum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    JSON,
    String,
    Table,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.modules.activos.models import Activo, PlanMaestroTarea, TipoMantenimiento
from app.modules.auth.models import Usuario


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [str(member.value) for member in enum_cls]


class EstadoTarea(str, enum.Enum):
    PENDIENTE = "PENDIENTE"
    EN_PROCESO = "EN_PROCESO"
    COMPLETADA = "COMPLETADA"
    REPROGRAMADA = "REPROGRAMADA"
    CANCELADA = "CANCELADA"


class PrioridadTarea(str, enum.Enum):
    ALTA = "ALTA"
    MEDIA = "MEDIA"
    BAJA = "BAJA"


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
    historial: Mapped[list["PlanificacionHistorialCambio"]] = relationship(
        "PlanificacionHistorialCambio",
        back_populates="planificacion",
        cascade="all, delete-orphan",
        order_by="PlanificacionHistorialCambio.created_at.desc(), PlanificacionHistorialCambio.id.desc()",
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
    tipo_mantenimiento: Mapped[TipoMantenimiento] = mapped_column(
        SAEnum(
            TipoMantenimiento,
            name="tipo_mantenimiento",
            create_type=False,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=TipoMantenimiento.PREVENTIVO,
        server_default=text("'PREVENTIVO'::tipo_mantenimiento"),
    )
    prioridad: Mapped[PrioridadTarea] = mapped_column(
        SAEnum(
            PrioridadTarea,
            name="prioridad_tarea",
            create_type=False,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=PrioridadTarea.MEDIA,
        server_default=text("'MEDIA'::prioridad_tarea"),
    )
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
    hora_inicio: Mapped[time | None] = mapped_column(Time, nullable=True)
    hora_fin: Mapped[time | None] = mapped_column(Time, nullable=True)
    primer_responsable_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("usuarios.id", ondelete="SET NULL"),
        nullable=True,
    )
    evidencia_observacion: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidencia_actualizada_por_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("usuarios.id", ondelete="SET NULL"),
        nullable=True,
    )
    evidencia_actualizada_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    firma_tecnico_img: Mapped[str | None] = mapped_column(Text, nullable=True)
    firmado_por_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("usuarios.id", ondelete="SET NULL"),
        nullable=True,
    )
    firmado_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    conciliacion_piezas: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON,
        nullable=True,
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
    evidencia_actualizada_por: Mapped[Usuario | None] = relationship(
        "Usuario",
        foreign_keys=[evidencia_actualizada_por_id],
    )
    firmado_por: Mapped[Usuario | None] = relationship(
        "Usuario",
        foreign_keys=[firmado_por_id],
    )
    evidencias: Mapped[list["PlanificacionTareaEvidencia"]] = relationship(
        "PlanificacionTareaEvidencia",
        back_populates="planificacion_tarea",
        cascade="all, delete-orphan",
        order_by="PlanificacionTareaEvidencia.created_at.asc(), PlanificacionTareaEvidencia.id.asc()",
    )

    @property
    def tiene_firma_tecnico(self) -> bool:
        return bool(self.firma_tecnico_img)

    @property
    def evidencias_count(self) -> int:
        return len(self.evidencias) if self.evidencias is not None else 0


class PlanificacionTareaEvidencia(Base):
    __tablename__ = "planificacion_tarea_evidencias"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    planificacion_tarea_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("planificacion_tareas.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    foto_url: Mapped[str] = mapped_column(Text, nullable=False)
    subido_por_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("usuarios.id"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    planificacion_tarea: Mapped[PlanificacionTarea] = relationship(
        "PlanificacionTarea",
        back_populates="evidencias",
    )
    subido_por: Mapped[Usuario] = relationship("Usuario", foreign_keys=[subido_por_id])


class HorarioTecnico(Base):
    __tablename__ = "horarios_tecnicos"
    __table_args__ = (
        UniqueConstraint(
            "usuario_id",
            "fecha",
            name="uq_horario_tecnico_usuario_fecha",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    usuario_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("usuarios.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fecha: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    hora_inicio: Mapped[time | None] = mapped_column(Time, nullable=True)
    hora_fin: Mapped[time | None] = mapped_column(Time, nullable=True)
    turno_nombre: Mapped[str | None] = mapped_column(String(60), nullable=True)
    es_descanso: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    observacion: Mapped[str | None] = mapped_column(String(200), nullable=True)
    creado_por_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("usuarios.id", ondelete="SET NULL"),
        nullable=True,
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

    usuario: Mapped[Usuario] = relationship("Usuario", foreign_keys=[usuario_id])


class PlanificacionHistorialCambio(Base):
    __tablename__ = "planificacion_historial_cambios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    planificacion_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("planificaciones_semanales.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tarea_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("planificacion_tareas.id", ondelete="SET NULL"),
        nullable=True,
    )
    usuario_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("usuarios.id"),
        nullable=False,
    )
    accion: Mapped[str] = mapped_column(String(50), nullable=False)
    detalle: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    planificacion: Mapped[PlanificacionSemanal] = relationship(
        "PlanificacionSemanal",
        back_populates="historial",
    )
    usuario: Mapped[Usuario] = relationship("Usuario", foreign_keys=[usuario_id])
