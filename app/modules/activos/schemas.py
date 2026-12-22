from datetime import date, datetime
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.activos.models import EstadoActivo, NivelCriticidad, TipoMantenimiento

T = TypeVar("T")

NAN_LITERALS = {"nan", "none", "null", ""}


def _clean_optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if cleaned.lower() in NAN_LITERALS:
        return None
    return cleaned


def _clean_upper_code(value: str | None) -> str | None:
    cleaned = _clean_optional_str(value)
    return cleaned.upper() if cleaned else None


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
    total_pages: int


# =========================================================
# UBICACIONES
# =========================================================
class UbicacionBase(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=100)
    area_madre: str = Field(..., min_length=2, max_length=100)

    @field_validator("nombre", "area_madre")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) < 2:
            raise ValueError("El campo debe contener al menos 2 caracteres.")
        return cleaned


class UbicacionCreate(UbicacionBase):
    codigo: str = Field(..., min_length=1, max_length=10, examples=["ZH"])

    @field_validator("codigo")
    @classmethod
    def normalize_codigo(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("El código de ubicación es obligatorio.")
        return cleaned


class UbicacionUpdate(BaseModel):
    nombre: str | None = Field(default=None, min_length=2, max_length=100)
    area_madre: str | None = Field(default=None, min_length=2, max_length=100)

    @field_validator("nombre", "area_madre")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if len(cleaned) < 2:
            raise ValueError("El campo debe contener al menos 2 caracteres.")
        return cleaned


class UbicacionResponse(BaseModel):
    codigo: str
    nombre: str
    area_madre: str

    model_config = ConfigDict(from_attributes=True)


# =========================================================
# CATEGORÍAS DE ACTIVO
# =========================================================
class CategoriaActivoCreate(BaseModel):
    codigo: str = Field(..., min_length=1, max_length=10, examples=["EQ"])
    nombre: str = Field(..., min_length=2, max_length=100, examples=["EQUIPOS Y MAQUINARIA"])

    @field_validator("codigo")
    @classmethod
    def normalize_codigo(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("El código de categoría es obligatorio.")
        return cleaned

    @field_validator("nombre")
    @classmethod
    def normalize_nombre(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) < 2:
            raise ValueError("El nombre debe tener al menos 2 caracteres.")
        return cleaned


class CategoriaActivoUpdate(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=100)

    @field_validator("nombre")
    @classmethod
    def normalize_nombre(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) < 2:
            raise ValueError("El nombre debe tener al menos 2 caracteres.")
        return cleaned


class CategoriaActivoResponse(BaseModel):
    codigo: str
    nombre: str

    model_config = ConfigDict(from_attributes=True)


# =========================================================
# ACTIVOS
# =========================================================
class ActivoCreate(BaseModel):
    codigo_activo: str | None = Field(
        default=None,
        max_length=30,
        examples=["AF-EQ-0082"],
        description="Si se omite o viene vacío, se autogenera como AF-<CAT>-NNNN.",
    )
    nombre: str = Field(..., min_length=2, max_length=150)
    tipo_activo: str = Field(default="EQUIPO", min_length=2, max_length=50)
    categoria_codigo: str | None = Field(default=None, max_length=10)
    ubicacion_codigo: str | None = Field(default=None, max_length=10)
    marca: str | None = Field(default=None, max_length=100)
    modelo: str | None = Field(default=None, max_length=100)
    serie: str | None = Field(default=None, max_length=100)
    estado: EstadoActivo = EstadoActivo.OPERATIVO
    criticidad: NivelCriticidad = NivelCriticidad.B
    es_grupo: bool = False
    cantidad_total: int = Field(default=1, ge=1)

    @field_validator("codigo_activo")
    @classmethod
    def clean_codigo_activo(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned:
            return None
        if len(cleaned) < 2:
            raise ValueError("El código del activo debe tener al menos 2 caracteres.")
        return cleaned

    @field_validator("nombre", "tipo_activo")
    @classmethod
    def clean_required_str(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("El campo debe tener al menos 2 caracteres.")
        return cleaned

    @field_validator("categoria_codigo", "ubicacion_codigo")
    @classmethod
    def clean_fk_codes(cls, value: str | None) -> str | None:
        return _clean_upper_code(value)

    @field_validator("marca", "modelo", "serie")
    @classmethod
    def clean_optional_meta(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)

    @model_validator(mode="after")
    def validate_group_quantity(self) -> "ActivoCreate":
        if not self.es_grupo and self.cantidad_total != 1:
            raise ValueError(
                "Para activos individuales (es_grupo=false), cantidad_total debe ser 1."
            )
        return self


class ActivoUpdate(BaseModel):
    codigo_activo: str | None = Field(default=None, min_length=2, max_length=30)
    nombre: str | None = Field(default=None, min_length=2, max_length=150)
    tipo_activo: str | None = Field(default=None, min_length=2, max_length=50)
    categoria_codigo: str | None = Field(default=None, max_length=10)
    ubicacion_codigo: str | None = Field(default=None, max_length=10)
    marca: str | None = Field(default=None, max_length=100)
    modelo: str | None = Field(default=None, max_length=100)
    serie: str | None = Field(default=None, max_length=100)
    estado: EstadoActivo | None = None
    criticidad: NivelCriticidad | None = None
    es_grupo: bool | None = None
    cantidad_total: int | None = Field(default=None, ge=1)

    @field_validator("codigo_activo")
    @classmethod
    def clean_codigo_activo(cls, value: str | None) -> str | None:
        return _clean_upper_code(value)

    @field_validator("nombre", "tipo_activo")
    @classmethod
    def clean_optional_required_str(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("El campo debe tener al menos 2 caracteres.")
        return cleaned

    @field_validator("categoria_codigo", "ubicacion_codigo")
    @classmethod
    def clean_fk_codes(cls, value: str | None) -> str | None:
        return _clean_upper_code(value)

    @field_validator("marca", "modelo", "serie")
    @classmethod
    def clean_optional_meta(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)


class ActivoResumenResponse(BaseModel):
    """Resumen ligero del activo embebido en las consultas del Plan Maestro."""

    id: int
    codigo_activo: str
    nombre: str
    ubicacion_codigo: str | None
    categoria_codigo: str | None
    estado: EstadoActivo
    criticidad: NivelCriticidad
    es_grupo: bool
    cantidad_total: int

    model_config = ConfigDict(from_attributes=True)


class ActivoResponse(BaseModel):
    id: int
    codigo_activo: str
    nombre: str
    tipo_activo: str
    categoria_codigo: str | None
    ubicacion_codigo: str | None
    marca: str | None
    modelo: str | None
    serie: str | None
    estado: EstadoActivo
    criticidad: NivelCriticidad
    es_grupo: bool
    cantidad_total: int
    created_at: datetime
    updated_at: datetime
    categoria: CategoriaActivoResponse | None = None
    ubicacion: UbicacionResponse | None = None

    model_config = ConfigDict(from_attributes=True)


# =========================================================
# PLAN MAESTRO DE TAREAS
# =========================================================
class PlanMaestroTareaCreate(BaseModel):
    codigo_tarea: str | None = Field(
        default=None,
        max_length=20,
        examples=["PM-125"],
        description="Si se omite o viene vacío, se autogenera secuencialmente como PM-NNN.",
    )
    activo_id: int = Field(..., ge=1)
    actividad: str = Field(..., min_length=3)
    tipo_mantenimiento: TipoMantenimiento = TipoMantenimiento.PREVENTIVO
    especialidad: str | None = Field(default=None, max_length=50)
    area_responsable: str | None = Field(default=None, max_length=50)
    numero_tecnicos: int = Field(default=1, ge=1)
    tiempo_estimado_min: int = Field(default=0, ge=0)
    frecuencia: str = Field(..., min_length=2, max_length=30, examples=["SEMANAL"])
    codigo_frecuencia: str | None = Field(default=None, max_length=15)
    base_programacion: str | None = Field(default="Calendario", max_length=30)
    fecha_primer_vencimiento: date | None = None
    regla_programacion: str | None = Field(default="Fija", max_length=30)
    tolerancia_dias: int | None = Field(default=0, ge=0)
    requiere_equipo_parado: bool = False
    grupo_ot: str | None = Field(default=None, max_length=20)
    estado: str = Field(default="VALIDADO", min_length=2, max_length=20)

    @field_validator("codigo_tarea")
    @classmethod
    def clean_optional_codigo_tarea(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned:
            return None
        if len(cleaned) < 2:
            raise ValueError("El código de tarea debe tener al menos 2 caracteres.")
        return cleaned

    @field_validator("frecuencia", "estado")
    @classmethod
    def clean_upper_required(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) < 2:
            raise ValueError("El campo debe tener al menos 2 caracteres.")
        return cleaned

    @field_validator("actividad")
    @classmethod
    def clean_actividad(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("La descripción de la actividad es demasiado corta.")
        return cleaned

    @field_validator("especialidad", "area_responsable", "codigo_frecuencia", "grupo_ot")
    @classmethod
    def clean_upper_optional(cls, value: str | None) -> str | None:
        return _clean_upper_code(value)

    @field_validator("base_programacion", "regla_programacion")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)


class PlanMaestroTareaUpdate(BaseModel):
    codigo_tarea: str | None = Field(default=None, min_length=2, max_length=20)
    activo_id: int | None = Field(default=None, ge=1)
    actividad: str | None = Field(default=None, min_length=3)
    tipo_mantenimiento: TipoMantenimiento | None = None
    especialidad: str | None = Field(default=None, max_length=50)
    area_responsable: str | None = Field(default=None, max_length=50)
    numero_tecnicos: int | None = Field(default=None, ge=1)
    tiempo_estimado_min: int | None = Field(default=None, ge=0)
    frecuencia: str | None = Field(default=None, min_length=2, max_length=30)
    codigo_frecuencia: str | None = Field(default=None, max_length=15)
    base_programacion: str | None = Field(default=None, max_length=30)
    fecha_primer_vencimiento: date | None = None
    regla_programacion: str | None = Field(default=None, max_length=30)
    tolerancia_dias: int | None = Field(default=None, ge=0)
    requiere_equipo_parado: bool | None = None
    grupo_ot: str | None = Field(default=None, max_length=20)
    estado: str | None = Field(default=None, min_length=2, max_length=20)

    @field_validator("codigo_tarea", "frecuencia", "estado")
    @classmethod
    def clean_upper_optional_req(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if len(cleaned) < 2:
            raise ValueError("El campo debe tener al menos 2 caracteres.")
        return cleaned

    @field_validator("actividad")
    @classmethod
    def clean_actividad(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("La descripción de la actividad es demasiado corta.")
        return cleaned

    @field_validator("especialidad", "area_responsable", "codigo_frecuencia", "grupo_ot")
    @classmethod
    def clean_upper_optional(cls, value: str | None) -> str | None:
        return _clean_upper_code(value)

    @field_validator("base_programacion", "regla_programacion")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)


class PlanMaestroTareaResponse(BaseModel):
    id: int
    codigo_tarea: str
    activo_id: int
    actividad: str
    tipo_mantenimiento: TipoMantenimiento
    especialidad: str | None
    area_responsable: str | None
    numero_tecnicos: int
    tiempo_estimado_min: int
    frecuencia: str
    codigo_frecuencia: str | None
    base_programacion: str | None
    fecha_primer_vencimiento: date | None
    regla_programacion: str | None
    tolerancia_dias: int | None
    requiere_equipo_parado: bool
    grupo_ot: str | None
    estado: str
    activo: ActivoResumenResponse | None = None

    model_config = ConfigDict(from_attributes=True)

    @field_validator("grupo_ot", mode="before")
    @classmethod
    def sanitize_nan_grupo_ot(cls, value: str | None) -> str | None:
        """Convierte literales 'NaN' heredados de migración Excel en null limpio."""
        return _clean_optional_str(value)


class GrupoOtResumenResponse(BaseModel):
    grupo_ot: str
    activo_id: int
    codigo_activo: str
    activo_nombre: str
    frecuencia: str | None
    total_tareas: int
