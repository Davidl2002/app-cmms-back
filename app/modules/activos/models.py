from datetime import date, datetime
import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _enum_values(enum_cls: type[enum.Enum]) -> list[str]:
    return [str(member.value) for member in enum_cls]


class EstadoActivo(str, enum.Enum):
    OPERATIVO = "OPERATIVO"
    FUERA_DE_SERVICIO = "FUERA DE SERVICIO"
    MANTENIMIENTO = "MANTENIMIENTO"


class NivelCriticidad(str, enum.Enum):
    A = "A"
    B = "B"
    C = "C"


class TipoMantenimiento(str, enum.Enum):
    PREVENTIVO = "PREVENTIVO"
    CORRECTIVO = "CORRECTIVO"
    TEMPORAL = "TEMPORAL"
    OTRO = "OTRO"


class Ubicacion(Base):
    __tablename__ = "ubicaciones"

    codigo: Mapped[str] = mapped_column(String(10), primary_key=True)
    nombre: Mapped[str] = mapped_column(String(100), nullable=False)
    area_madre: Mapped[str] = mapped_column(String(100), nullable=False)

    activos: Mapped[list["Activo"]] = relationship("Activo", back_populates="ubicacion")


class CategoriaActivo(Base):
    __tablename__ = "categorias_activo"

    codigo: Mapped[str] = mapped_column(String(10), primary_key=True)
    nombre: Mapped[str] = mapped_column(String(100), nullable=False)

    activos: Mapped[list["Activo"]] = relationship("Activo", back_populates="categoria")


class Activo(Base):
    __tablename__ = "activos"
    __table_args__ = (
        CheckConstraint("cantidad_total >= 1", name="activos_cantidad_total_check"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    codigo_activo: Mapped[str] = mapped_column(String(30), unique=True, nullable=False, index=True)
    nombre: Mapped[str] = mapped_column(String(150), nullable=False)
    tipo_activo: Mapped[str] = mapped_column(String(50), nullable=False)
    categoria_codigo: Mapped[str | None] = mapped_column(
        String(10),
        ForeignKey("categorias_activo.codigo"),
        nullable=True,
    )
    ubicacion_codigo: Mapped[str | None] = mapped_column(
        String(10),
        ForeignKey("ubicaciones.codigo"),
        nullable=True,
    )
    marca: Mapped[str | None] = mapped_column(String(100), nullable=True)
    modelo: Mapped[str | None] = mapped_column(String(100), nullable=True)
    serie: Mapped[str | None] = mapped_column(String(100), nullable=True)
    estado: Mapped[EstadoActivo] = mapped_column(
        SAEnum(
            EstadoActivo,
            name="estado_activo",
            create_type=False,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=EstadoActivo.OPERATIVO,
        server_default=text("'OPERATIVO'::estado_activo"),
    )
    criticidad: Mapped[NivelCriticidad] = mapped_column(
        SAEnum(
            NivelCriticidad,
            name="nivel_criticidad",
            create_type=False,
            values_callable=_enum_values,
        ),
        nullable=False,
        default=NivelCriticidad.B,
        server_default=text("'B'::nivel_criticidad"),
    )
    es_grupo: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    cantidad_total: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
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

    categoria: Mapped[CategoriaActivo | None] = relationship(
        "CategoriaActivo",
        back_populates="activos",
    )
    ubicacion: Mapped[Ubicacion | None] = relationship(
        "Ubicacion",
        back_populates="activos",
    )
    tareas_plan_maestro: Mapped[list["PlanMaestroTarea"]] = relationship(
        "PlanMaestroTarea",
        back_populates="activo",
    )


class PlanMaestroTarea(Base):
    __tablename__ = "plan_maestro_tareas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    codigo_tarea: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    activo_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("activos.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    actividad: Mapped[str] = mapped_column(Text, nullable=False)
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
    especialidad: Mapped[str | None] = mapped_column(String(50), nullable=True)
    area_responsable: Mapped[str | None] = mapped_column(String(50), nullable=True)
    numero_tecnicos: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    tiempo_estimado_min: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    frecuencia: Mapped[str] = mapped_column(String(30), nullable=False)
    codigo_frecuencia: Mapped[str | None] = mapped_column(String(15), nullable=True)
    base_programacion: Mapped[str | None] = mapped_column(String(30), nullable=True)
    fecha_primer_vencimiento: Mapped[date | None] = mapped_column(Date, nullable=True)
    regla_programacion: Mapped[str | None] = mapped_column(String(30), nullable=True)
    tolerancia_dias: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        default=0,
        server_default=text("0"),
    )
    requiere_equipo_parado: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    grupo_ot: Mapped[str | None] = mapped_column(String(20), nullable=True)
    estado: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="VALIDADO",
        server_default=text("'VALIDADO'::character varying"),
    )

    activo: Mapped[Activo] = relationship("Activo", back_populates="tareas_plan_maestro")
