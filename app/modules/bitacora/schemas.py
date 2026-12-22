from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.activos.models import TipoMantenimiento
from app.modules.activos.schemas import ActivoResumenResponse
from app.modules.bitacora.models import PrioridadTarea
from app.modules.ordenes_trabajo.models import EstadoOT
from app.modules.ordenes_trabajo.schemas import OTChecklistItemCreate
from app.modules.planificacion.models import EstadoTarea
from app.modules.planificacion.schemas import ResponsableResumenResponse

NAN_LITERALS = {"nan", "none", "null", ""}


def _clean_optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if cleaned.lower() in NAN_LITERALS:
        return None
    return cleaned


class BitacoraOTMiniResponse(BaseModel):
    id: int
    codigo_ot: str
    estado: EstadoOT
    fecha_emision: date

    model_config = ConfigDict(from_attributes=True)


class BitacoraEvidenciaResponse(BaseModel):
    id: int
    bitacora_id: int
    observacion: str | None
    foto_key: str = Field(..., description="Clave relativa almacenada en PostgreSQL")
    foto_url: str = Field(..., description="URL firmada temporal para visualización segura")
    subido_por_id: int
    created_at: datetime
    subido_por: ResponsableResumenResponse | None = None

    model_config = ConfigDict(from_attributes=True)


class BitacoraCreate(BaseModel):
    activo_id: int | None = Field(default=None, ge=1)
    equipo_texto: str | None = Field(
        default=None,
        max_length=150,
        description="Nombre libre del equipo o área cuando no se selecciona activo_id del catálogo.",
    )
    unidad_ref: str | None = Field(default=None, max_length=50)
    descripcion_hallazgo: str | None = None
    actividad_realizada: str = Field(..., min_length=3)
    estado: EstadoTarea = EstadoTarea.COMPLETADA
    tipo_mantenimiento: TipoMantenimiento = TipoMantenimiento.CORRECTIVO
    prioridad: PrioridadTarea = PrioridadTarea.MEDIA
    fecha_inicio: date | None = Field(
        default=None,
        description="Por defecto usa la fecha actual y calcula automáticamente año y semana ISO.",
    )
    fecha_fin: date | None = None
    anio: int | None = Field(default=None, ge=2020, le=2100)
    numero_semana: int | None = Field(default=None, ge=1, le=53)
    tiempo_empleado_min: int | None = Field(default=None, ge=0)
    observaciones: str | None = None
    responsable_ids: list[int] = Field(
        default_factory=list,
        description="IDs de técnicos responsables (si un técnico lo omite, se auto-asigna).",
    )

    @field_validator("actividad_realizada")
    @classmethod
    def clean_actividad(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("La actividad realizada debe tener al menos 3 caracteres.")
        return cleaned

    @field_validator(
        "equipo_texto",
        "unidad_ref",
        "descripcion_hallazgo",
        "observaciones",
    )
    @classmethod
    def clean_optional_texts(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)

    @field_validator("responsable_ids")
    @classmethod
    def deduplicate_ids(cls, value: list[int]) -> list[int]:
        seen: list[int] = []
        for uid in value:
            if uid < 1:
                raise ValueError("Los IDs de responsables deben ser enteros positivos.")
            if uid not in seen:
                seen.append(uid)
        return seen

    @model_validator(mode="after")
    def validate_dates_and_target(self) -> "BitacoraCreate":
        if self.activo_id is None and not self.equipo_texto:
            raise ValueError("Debe especificar activo_id o equipo_texto.")
        if self.fecha_inicio is None:
            self.fecha_inicio = date.today()
        if self.fecha_fin is not None and self.fecha_fin < self.fecha_inicio:
            raise ValueError("fecha_fin no puede ser anterior a fecha_inicio.")

        iso = self.fecha_inicio.isocalendar()
        if self.anio is None:
            self.anio = iso.year
        if self.numero_semana is None:
            self.numero_semana = iso.week
        return self


class BitacoraUpdate(BaseModel):
    activo_id: int | None = Field(default=None, ge=1)
    equipo_texto: str | None = Field(default=None, max_length=150)
    unidad_ref: str | None = Field(default=None, max_length=50)
    descripcion_hallazgo: str | None = None
    actividad_realizada: str | None = Field(default=None, min_length=3)
    estado: EstadoTarea | None = None
    tipo_mantenimiento: TipoMantenimiento | None = None
    prioridad: PrioridadTarea | None = None
    fecha_inicio: date | None = None
    fecha_fin: date | None = None
    anio: int | None = Field(default=None, ge=2020, le=2100)
    numero_semana: int | None = Field(default=None, ge=1, le=53)
    tiempo_empleado_min: int | None = Field(default=None, ge=0)
    observaciones: str | None = None
    responsable_ids: list[int] | None = None

    @field_validator("actividad_realizada")
    @classmethod
    def clean_actividad(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("La actividad realizada debe tener al menos 3 caracteres.")
        return cleaned

    @field_validator(
        "equipo_texto",
        "unidad_ref",
        "descripcion_hallazgo",
        "observaciones",
    )
    @classmethod
    def clean_optional_texts(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)

    @field_validator("responsable_ids")
    @classmethod
    def deduplicate_ids(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        seen: list[int] = []
        for uid in value:
            if uid < 1:
                raise ValueError("Los IDs de responsables deben ser enteros positivos.")
            if uid not in seen:
                seen.append(uid)
        return seen


class BitacoraGenerarOTRequest(BaseModel):
    area_zona: str | None = Field(default=None, max_length=120)
    cantidad_unidades: int | None = Field(default=None, ge=1)
    realizado_por_id: int | None = Field(default=None, ge=1)
    checklist_items: list[OTChecklistItemCreate] = Field(
        default_factory=list,
        description="Ítems opcionales de checklist; si se omite se genera uno a partir del hallazgo/actividad.",
    )

    @field_validator("area_zona")
    @classmethod
    def clean_area(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)


class BitacoraResumenResponse(BaseModel):
    id: int
    anio: int
    numero_semana: int
    activo_id: int | None
    equipo_texto: str | None
    unidad_ref: str | None
    descripcion_hallazgo: str | None
    actividad_realizada: str
    estado: EstadoTarea
    tipo_mantenimiento: TipoMantenimiento
    prioridad: PrioridadTarea
    fecha_inicio: date
    fecha_fin: date | None
    tiempo_empleado_min: int | None
    tiempo_acumulado_seg: int = 0
    inicio_tramo_at: datetime | None = None
    en_pausa: bool = False
    ot_id: int | None
    observaciones: str | None
    registrado_por_id: int
    created_at: datetime
    updated_at: datetime
    activo: ActivoResumenResponse | None = None
    orden_trabajo: BitacoraOTMiniResponse | None = None
    registrado_por: ResponsableResumenResponse | None = None
    responsables: list[ResponsableResumenResponse] = Field(default_factory=list)
    total_evidencias: int = 0

    model_config = ConfigDict(from_attributes=True)


class BitacoraDetalleResponse(BaseModel):
    id: int
    anio: int
    numero_semana: int
    activo_id: int | None
    equipo_texto: str | None
    unidad_ref: str | None
    descripcion_hallazgo: str | None
    actividad_realizada: str
    estado: EstadoTarea
    tipo_mantenimiento: TipoMantenimiento
    prioridad: PrioridadTarea
    fecha_inicio: date
    fecha_fin: date | None
    tiempo_empleado_min: int | None
    tiempo_acumulado_seg: int = 0
    inicio_tramo_at: datetime | None = None
    en_pausa: bool = False
    ot_id: int | None
    observaciones: str | None
    registrado_por_id: int
    created_at: datetime
    updated_at: datetime
    activo: ActivoResumenResponse | None = None
    orden_trabajo: BitacoraOTMiniResponse | None = None
    registrado_por: ResponsableResumenResponse | None = None
    responsables: list[ResponsableResumenResponse] = Field(default_factory=list)
    evidencias: list[BitacoraEvidenciaResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)
