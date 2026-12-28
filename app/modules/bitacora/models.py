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
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.modules.activos.models import Activo, TipoMantenimiento
from app.modules.auth.models import Usuario
from app.modules.ordenes_trabajo.models import OrdenTrabajo
from app.modules.planificacion.models import EstadoTarea, PrioridadTarea


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [str(member.value) for member in enum_cls]


bitacora_responsables = Table(
    "bitacora_responsables",
    Base.metadata,
    Column(
        "bitacora_id",
        Integer,
        ForeignKey("bitacora_mantenimiento.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "usuario_id",
        Integer,
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
        primary_key=True,
    ),
)


class BitacoraMantenimiento(Base):
    __tablename__ = "bitacora_mantenimiento"
    __table_args__ = (
        CheckConstraint(
            "numero_semana >= 1 AND numero_semana <= 53",
            name="bitacora_mantenimiento_numero_semana_check",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    anio: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    numero_semana: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    activo_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("activos.id"),
        nullable=True,
        index=True,
    )
    equipo_texto: Mapped[str | None] = mapped_column(String(150), nullable=True)
    unidad_ref: Mapped[str | None] = mapped_column(String(50), nullable=True)
    descripcion_hallazgo: Mapped[str | None] = mapped_column(Text, nullable=True)
    actividad_realizada: Mapped[str] = mapped_column(Text, nullable=False)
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
    tipo_mantenimiento: Mapped[TipoMantenimiento] = mapped_column(
        SAEnum(
            TipoMantenimiento,
            name="tipo_mantenimiento",
            create_type=False,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=TipoMantenimiento.CORRECTIVO,
        server_default=text("'CORRECTIVO'::tipo_mantenimiento"),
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
    fecha_inicio: Mapped[date] = mapped_column(
        Date,
        nullable=False,
        server_default=text("CURRENT_DATE"),
        index=True,
    )
    fecha_fin: Mapped[date | None] = mapped_column(Date, nullable=True)
    tiempo_empleado_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tiempo_acumulado_seg: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    inicio_tramo_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    en_pausa: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    ot_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("ordenes_trabajo.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    planificacion_tarea_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("planificacion_tareas.id", ondelete="CASCADE"),
        nullable=True,
        unique=True,
        index=True,
    )
    observaciones: Mapped[str | None] = mapped_column(Text, nullable=True)
    registrado_por_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("usuarios.id"),
        nullable=False,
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

    activo: Mapped[Activo | None] = relationship("Activo")
    orden_trabajo: Mapped[OrdenTrabajo | None] = relationship("OrdenTrabajo")
    registrado_por: Mapped[Usuario] = relationship(
        "Usuario",
        foreign_keys=[registrado_por_id],
    )
    responsables: Mapped[list[Usuario]] = relationship(
        "Usuario",
        secondary=bitacora_responsables,
        order_by="Usuario.codigo_tecnico.asc().nulls_last(), Usuario.nombre_completo.asc()",
    )
    evidencias: Mapped[list["BitacoraEvidencia"]] = relationship(
        "BitacoraEvidencia",
        back_populates="bitacora",
        cascade="all, delete-orphan",
        order_by="BitacoraEvidencia.created_at.asc(), BitacoraEvidencia.id.asc()",
    )


class BitacoraEvidencia(Base):
    __tablename__ = "bitacora_evidencias"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    bitacora_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("bitacora_mantenimiento.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    observacion: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Almacena únicamente la clave relativa en MinIO/S3 (ej. bitacora/2026/12/abc_foto.jpg)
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

    bitacora: Mapped[BitacoraMantenimiento] = relationship(
        "BitacoraMantenimiento",
        back_populates="evidencias",
    )
    subido_por: Mapped[Usuario] = relationship("Usuario")
