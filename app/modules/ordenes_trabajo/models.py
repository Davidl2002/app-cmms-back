from datetime import date, datetime
import enum
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.modules.activos.models import Activo, PlanMaestroTarea, TipoMantenimiento
from app.modules.auth.models import Usuario
from app.modules.planificacion.models import PlanificacionTarea


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [str(member.value) for member in enum_cls]


class EstadoOT(str, enum.Enum):
    ABIERTA = "ABIERTA"
    EN_PROCESO = "EN_PROCESO"
    PENDIENTE_APROBACION = "PENDIENTE_APROBACION"
    CERRADA = "CERRADA"


class OrdenTrabajo(Base):
    __tablename__ = "ordenes_trabajo"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    codigo_ot: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, index=True)
    planificacion_tarea_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("planificacion_tareas.id"),
        nullable=True,
        index=True,
    )
    activo_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("activos.id"),
        nullable=True,
        index=True,
    )
    area_zona: Mapped[str | None] = mapped_column(String(120), nullable=True)
    codigo_interno_equipo: Mapped[str | None] = mapped_column(String(50), nullable=True)
    unidad_ref: Mapped[str | None] = mapped_column(String(50), nullable=True)
    cantidad_unidades: Mapped[int | None] = mapped_column(Integer, nullable=True)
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
    fecha_emision: Mapped[date] = mapped_column(
        Date,
        nullable=False,
        server_default=text("CURRENT_DATE"),
    )
    fecha_inicio: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fecha_fin: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tiempo_real_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reporte_trabajo: Mapped[str | None] = mapped_column(Text, nullable=True)
    observaciones_mtto: Mapped[str | None] = mapped_column(Text, nullable=True)
    observaciones_produccion: Mapped[str | None] = mapped_column(Text, nullable=True)
    estado: Mapped[EstadoOT] = mapped_column(
        SAEnum(
            EstadoOT,
            name="estado_ot",
            create_type=False,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=EstadoOT.ABIERTA,
        server_default=text("'ABIERTA'::estado_ot"),
    )
    realizado_por_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("usuarios.id"),
        nullable=True,
    )
    aprobado_por_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("usuarios.id"),
        nullable=True,
    )
    aprobado_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verificado_por_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("usuarios.id"),
        nullable=True,
    )
    verificado_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    firma_realizado_img: Mapped[str | None] = mapped_column(Text, nullable=True)
    firma_aprobado_img: Mapped[str | None] = mapped_column(Text, nullable=True)
    firma_verificado_img: Mapped[str | None] = mapped_column(Text, nullable=True)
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

    planificacion_tarea: Mapped[PlanificacionTarea | None] = relationship("PlanificacionTarea")
    activo: Mapped[Activo | None] = relationship("Activo")
    realizado_por: Mapped[Usuario | None] = relationship(
        "Usuario",
        foreign_keys=[realizado_por_id],
    )
    aprobado_por: Mapped[Usuario | None] = relationship(
        "Usuario",
        foreign_keys=[aprobado_por_id],
    )
    verificado_por: Mapped[Usuario | None] = relationship(
        "Usuario",
        foreign_keys=[verificado_por_id],
    )
    checklist_items: Mapped[list["OTTareaChecklist"]] = relationship(
        "OTTareaChecklist",
        back_populates="orden_trabajo",
        cascade="all, delete-orphan",
        order_by="OTTareaChecklist.id.asc()",
    )
    evidencias: Mapped[list["OTEvidencia"]] = relationship(
        "OTEvidencia",
        back_populates="orden_trabajo",
        cascade="all, delete-orphan",
        order_by="OTEvidencia.created_at.asc(), OTEvidencia.id.asc()",
    )
    historial: Mapped[list["OTHistorialCambio"]] = relationship(
        "OTHistorialCambio",
        back_populates="orden_trabajo",
        cascade="all, delete-orphan",
        order_by="OTHistorialCambio.created_at.desc(), OTHistorialCambio.id.desc()",
    )


class OTTareaChecklist(Base):
    __tablename__ = "ot_tareas_checklist"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ot_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("ordenes_trabajo.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan_maestro_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("plan_maestro_tareas.id"),
        nullable=True,
    )
    planificacion_tarea_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("planificacion_tareas.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    descripcion_tarea: Mapped[str] = mapped_column(Text, nullable=False)
    completada: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    observacion: Mapped[str | None] = mapped_column(Text, nullable=True)
    completada_por_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("usuarios.id"),
        nullable=True,
    )
    completada_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    orden_trabajo: Mapped[OrdenTrabajo] = relationship(
        "OrdenTrabajo",
        back_populates="checklist_items",
    )
    plan_maestro: Mapped[PlanMaestroTarea | None] = relationship("PlanMaestroTarea")
    completada_por: Mapped[Usuario | None] = relationship("Usuario")


class OTEvidencia(Base):
    __tablename__ = "ot_evidencias"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ot_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("ordenes_trabajo.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    observacion: Mapped[str] = mapped_column(Text, nullable=False)
    area_equipo_detalle: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Almacena únicamente la clave relativa de MinIO/S3 (ej. ot/2026/12/abc_foto.jpg)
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

    orden_trabajo: Mapped[OrdenTrabajo] = relationship(
        "OrdenTrabajo",
        back_populates="evidencias",
    )
    subido_por: Mapped[Usuario] = relationship("Usuario")


class OTHistorialCambio(Base):
    __tablename__ = "ot_historial_cambios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ot_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("ordenes_trabajo.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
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

    orden_trabajo: Mapped[OrdenTrabajo] = relationship(
        "OrdenTrabajo",
        back_populates="historial",
    )
    usuario: Mapped[Usuario] = relationship("Usuario")
