from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.activos.schemas import ActivoResumenResponse
from app.modules.auth.models import RolUsuario
from app.modules.planificacion.models import EstadoTarea

NAN_LITERALS = {"nan", "none", "null", ""}


def _clean_optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if cleaned.lower() in NAN_LITERALS:
        return None
    return cleaned


class ResponsableResumenResponse(BaseModel):
    id: int
    codigo_tecnico: str | None
    nombre_completo: str
    rol: RolUsuario
    especialidad: str | None

    model_config = ConfigDict(from_attributes=True)


class PlanMaestroMiniResponse(BaseModel):
    id: int
    codigo_tarea: str
    especialidad: str | None
    frecuencia: str
    numero_tecnicos: int = 1
    grupo_ot: str | None
    requiere_equipo_parado: bool

    model_config = ConfigDict(from_attributes=True)

    @field_validator("grupo_ot", mode="before")
    @classmethod
    def sanitize_nan_grupo_ot(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)


class SemanaMiniResponse(BaseModel):
    id: int
    anio: int
    numero_semana: int
    fecha_inicio: date
    fecha_fin: date

    model_config = ConfigDict(from_attributes=True)


# =========================================================
# TAREAS DE PLANIFICACIÓN
# =========================================================
class PlanificacionTareaCreate(BaseModel):
    """Permite crear tarea desde Plan Maestro (auto-hidratando campos) o de forma manual."""

    plan_maestro_id: int | None = Field(default=None, ge=1)
    activo_id: int | None = Field(default=None, ge=1)
    area_equipo_texto: str | None = Field(default=None, max_length=150)
    fecha_programada: date
    actividad: str | None = Field(
        default=None,
        description="Obligatoria en tareas manuales; si se envía plan_maestro_id se toma del Plan Maestro si se omite.",
    )
    tiempo_estimado_min: int | None = Field(default=None, ge=0)
    frecuencia: str | None = Field(default=None, max_length=30)
    estado: EstadoTarea = EstadoTarea.PENDIENTE
    unidad_ref: str | None = Field(
        default=None,
        max_length=50,
        description="Referencia de unidad o lote (ej. 'Coches #01 al #20')",
    )
    cantidad_unidades: int | None = Field(default=None, ge=1)
    apoyo_externo: str | None = Field(default=None, max_length=150)
    responsable_ids: list[int] = Field(
        default_factory=list,
        description="IDs de los técnicos/responsables asignados (relación N:M)",
    )

    @field_validator("area_equipo_texto", "actividad", "unidad_ref", "apoyo_externo")
    @classmethod
    def clean_texts(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)

    @field_validator("frecuencia")
    @classmethod
    def clean_frecuencia(cls, value: str | None) -> str | None:
        cleaned = _clean_optional_str(value)
        return cleaned.upper() if cleaned else None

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
    def validate_source_fields(self) -> "PlanificacionTareaCreate":
        if (
            self.plan_maestro_id is None
            and self.activo_id is None
            and not self.area_equipo_texto
        ):
            raise ValueError(
                "Debe especificar al menos un activo_id, plan_maestro_id o area_equipo_texto."
            )
        if self.plan_maestro_id is None and (not self.actividad or len(self.actividad) < 3):
            raise ValueError(
                "Para tareas manuales (sin plan_maestro_id), la actividad es obligatoria (mínimo 3 caracteres)."
            )
        return self


class PlanificacionTareaLoteCreate(BaseModel):
    tareas: list[PlanificacionTareaCreate] = Field(..., min_length=1, max_length=200)


class PlanificacionTareaUpdate(BaseModel):
    plan_maestro_id: int | None = Field(default=None, ge=1)
    activo_id: int | None = Field(default=None, ge=1)
    area_equipo_texto: str | None = Field(default=None, max_length=150)
    fecha_programada: date | None = None
    actividad: str | None = Field(default=None, min_length=3)
    tiempo_estimado_min: int | None = Field(default=None, ge=0)
    frecuencia: str | None = Field(default=None, max_length=30)
    estado: EstadoTarea | None = None
    unidad_ref: str | None = Field(default=None, max_length=50)
    cantidad_unidades: int | None = Field(default=None, ge=1)
    apoyo_externo: str | None = Field(default=None, max_length=150)
    responsable_ids: list[int] | None = None

    @field_validator("area_equipo_texto", "actividad", "unidad_ref", "apoyo_externo")
    @classmethod
    def clean_texts(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)

    @field_validator("frecuencia")
    @classmethod
    def clean_frecuencia(cls, value: str | None) -> str | None:
        cleaned = _clean_optional_str(value)
        return cleaned.upper() if cleaned else None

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


class PlanificacionTareaEstadoUpdate(BaseModel):
    estado: EstadoTarea


class PlanificacionTareaResponse(BaseModel):
    id: int
    planificacion_id: int
    plan_maestro_id: int | None
    activo_id: int | None
    area_equipo_texto: str | None
    fecha_programada: date
    actividad: str
    tiempo_estimado_min: int
    frecuencia: str | None
    estado: EstadoTarea
    unidad_ref: str | None
    cantidad_unidades: int | None
    apoyo_externo: str | None
    tiempo_acumulado_seg: int = 0
    inicio_tramo_at: datetime | None = None
    en_pausa: bool = False
    created_at: datetime
    updated_at: datetime
    activo: ActivoResumenResponse | None = None
    plan_maestro: PlanMaestroMiniResponse | None = None
    responsables: list[ResponsableResumenResponse] = Field(default_factory=list)
    planificacion: SemanaMiniResponse | None = None

    model_config = ConfigDict(from_attributes=True)


# =========================================================
# PLANIFICACIONES SEMANALES (RM-PSM-01)
# =========================================================
class PlanificacionSemanalCreate(BaseModel):
    anio: int = Field(..., ge=2020, le=2100, examples=[2026])
    numero_semana: int = Field(..., ge=1, le=53, examples=[50])
    fecha_inicio: date | None = Field(
        default=None,
        description="Si se omite, se calcula automáticamente el lunes ISO de (anio, numero_semana).",
    )
    fecha_fin: date | None = Field(
        default=None,
        description="Si se omite, se calcula automáticamente el domingo ISO de (anio, numero_semana).",
    )
    observaciones: str | None = None
    tareas: list[PlanificacionTareaCreate] = Field(
        default_factory=list,
        description="Lista opcional de tareas iniciales para crear la semana completa en una sola operación.",
    )

    @field_validator("observaciones")
    @classmethod
    def clean_obs(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)

    @model_validator(mode="after")
    def resolve_and_validate_dates(self) -> "PlanificacionSemanalCreate":
        if self.fecha_inicio is None or self.fecha_fin is None:
            try:
                iso_start = date.fromisocalendar(self.anio, self.numero_semana, 1)
                iso_end = date.fromisocalendar(self.anio, self.numero_semana, 7)
            except ValueError as exc:
                raise ValueError(
                    f"La semana ISO {self.numero_semana} no existe para el año {self.anio}."
                ) from exc
            if self.fecha_inicio is None:
                self.fecha_inicio = iso_start
            if self.fecha_fin is None:
                self.fecha_fin = iso_end

        if self.fecha_fin < self.fecha_inicio:
            raise ValueError("fecha_fin no puede ser anterior a fecha_inicio.")
        return self


class PlanificacionSemanalUpdate(BaseModel):
    fecha_inicio: date | None = None
    fecha_fin: date | None = None
    observaciones: str | None = None

    @field_validator("observaciones")
    @classmethod
    def clean_obs(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)


class PlanificacionSemanalResumenResponse(BaseModel):
    id: int
    anio: int
    numero_semana: int
    fecha_inicio: date
    fecha_fin: date
    creado_por_id: int
    observaciones: str | None
    created_at: datetime
    creado_por: ResponsableResumenResponse | None = None
    total_tareas: int = 0
    tareas_completadas: int = 0

    model_config = ConfigDict(from_attributes=True)


class PlanificacionSemanalDetalleResponse(BaseModel):
    id: int
    anio: int
    numero_semana: int
    fecha_inicio: date
    fecha_fin: date
    creado_por_id: int
    observaciones: str | None
    created_at: datetime
    creado_por: ResponsableResumenResponse | None = None
    tareas: list[PlanificacionTareaResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)
