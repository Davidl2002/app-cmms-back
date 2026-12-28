from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.activos.models import TipoMantenimiento
from app.modules.activos.schemas import ActivoResumenResponse
from app.modules.ordenes_trabajo.models import EstadoOT
from app.modules.planificacion.schemas import PlanMaestroMiniResponse, ResponsableResumenResponse

NAN_LITERALS = {"nan", "none", "null", ""}


def _clean_optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if cleaned.lower() in NAN_LITERALS:
        return None
    return cleaned


# =========================================================
# CHECKLIST DE OT
# =========================================================
class OTChecklistItemCreate(BaseModel):
    plan_maestro_id: int | None = Field(default=None, ge=1)
    planificacion_tarea_id: int | None = Field(default=None, ge=1)
    descripcion_tarea: str | None = Field(default=None)
    observacion: str | None = None

    @field_validator("descripcion_tarea")
    @classmethod
    def clean_desc(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) < 2:
            raise ValueError("La descripción de la tarea debe tener al menos 2 caracteres.")
        return cleaned

    @field_validator("observacion")
    @classmethod
    def clean_obs(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)

    @model_validator(mode="after")
    def validate_desc_or_plan(self) -> "OTChecklistItemCreate":
        if self.planificacion_tarea_id is None and not self.descripcion_tarea:
            raise ValueError("Debe indicar descripcion_tarea o planificacion_tarea_id.")
        return self


class OTChecklistItemUpdate(BaseModel):
    completada: bool
    observacion: str | None = None

    @field_validator("observacion")
    @classmethod
    def clean_obs(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)


class OTChecklistItemResponse(BaseModel):
    id: int
    ot_id: int
    plan_maestro_id: int | None
    planificacion_tarea_id: int | None = None
    descripcion_tarea: str
    completada: bool
    observacion: str | None
    completada_por_id: int | None
    completada_at: datetime | None
    plan_maestro: PlanMaestroMiniResponse | None = None
    completada_por: ResponsableResumenResponse | None = None

    model_config = ConfigDict(from_attributes=True)


# =========================================================
# EVIDENCIAS FOTOGRÁFICAS (MinIO / S3)
# =========================================================
class OTEvidenciaResponse(BaseModel):
    id: int
    ot_id: int
    observacion: str
    area_equipo_detalle: str | None
    foto_key: str = Field(..., description="Clave relativa almacenada en PostgreSQL")
    foto_url: str = Field(..., description="URL firmada temporal para visualización segura")
    subido_por_id: int
    created_at: datetime
    subido_por: ResponsableResumenResponse | None = None

    model_config = ConfigDict(from_attributes=True)


# =========================================================
# ÓRDENES DE TRABAJO (RM-OTC-01)
# =========================================================
class OrdenTrabajoCreate(BaseModel):
    planificacion_tarea_id: int | None = Field(default=None, ge=1)
    planificacion_tarea_ids: list[int] = Field(
        default_factory=list,
        description="Lista de IDs de tareas planificadas (del mismo día o de distintos días) para agrupar en una sola OT.",
    )
    activo_id: int | None = Field(default=None, ge=1)
    plan_maestro_id: int | None = Field(
        default=None,
        ge=1,
        description="Opcional en OTs directas: hidrata activo/tipo y su grupo_ot para el checklist.",
    )
    grupo_ot: str | None = Field(
        default=None,
        max_length=20,
        description="Código grupo_ot opcional (ej. GA-001) para poblar automáticamente el checklist.",
    )
    area_zona: str | None = Field(default=None, max_length=120)
    codigo_interno_equipo: str | None = Field(default=None, max_length=50)
    unidad_ref: str | None = Field(default=None, max_length=50)
    cantidad_unidades: int | None = Field(default=None, ge=1)
    tipo_mantenimiento: TipoMantenimiento | None = None
    fecha_emision: date | None = None
    reporte_trabajo: str | None = None
    observaciones_mtto: str | None = None
    observaciones_produccion: str | None = None
    realizado_por_id: int | None = Field(default=None, ge=1)
    checklist_items: list[OTChecklistItemCreate] = Field(
        default_factory=list,
        description="Ítems adicionales de checklist manuales.",
    )

    @field_validator(
        "grupo_ot",
        "area_zona",
        "codigo_interno_equipo",
        "unidad_ref",
        "reporte_trabajo",
        "observaciones_mtto",
        "observaciones_produccion",
    )
    @classmethod
    def clean_strings(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)

    @model_validator(mode="after")
    def validate_origin(self) -> "OrdenTrabajoCreate":
        if (
            self.planificacion_tarea_id is None
            and not self.planificacion_tarea_ids
            and self.activo_id is None
            and self.plan_maestro_id is None
            and not self.area_zona
        ):
            raise ValueError(
                "Debe indicar al menos planificacion_tarea_id, planificacion_tarea_ids, activo_id, plan_maestro_id o area_zona."
            )
        return self


class OrdenTrabajoUpdate(BaseModel):
    area_zona: str | None = Field(default=None, max_length=120)
    codigo_interno_equipo: str | None = Field(default=None, max_length=50)
    unidad_ref: str | None = Field(default=None, max_length=50)
    cantidad_unidades: int | None = Field(default=None, ge=1)
    tipo_mantenimiento: TipoMantenimiento | None = None
    tiempo_real_min: int | None = Field(default=None, ge=0)
    reporte_trabajo: str | None = None
    observaciones_mtto: str | None = None
    observaciones_produccion: str | None = None
    realizado_por_id: int | None = Field(default=None, ge=1)

    @field_validator(
        "area_zona",
        "codigo_interno_equipo",
        "unidad_ref",
        "reporte_trabajo",
        "observaciones_mtto",
        "observaciones_produccion",
    )
    @classmethod
    def clean_strings(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)


class OTEnviarAprobacionRequest(BaseModel):
    reporte_trabajo: str | None = None
    observaciones_mtto: str | None = None
    observaciones_produccion: str | None = None
    tiempo_real_min: int | None = Field(default=None, ge=0)
    firma_imagen: str | None = Field(default=None, max_length=700_000)

    @field_validator("reporte_trabajo", "observaciones_mtto", "observaciones_produccion")
    @classmethod
    def clean_strings(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)


class OTAprobarRequest(BaseModel):
    observaciones_mtto: str | None = None
    firma_imagen: str | None = Field(default=None, max_length=700_000)

    @field_validator("observaciones_mtto")
    @classmethod
    def clean_strings(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)


class OTVerificarRequest(BaseModel):
    observaciones_produccion: str | None = None
    firma_imagen: str | None = Field(default=None, max_length=700_000)

    @field_validator("observaciones_produccion")
    @classmethod
    def clean_strings(cls, value: str | None) -> str | None:
        return _clean_optional_str(value)


class OTRechazarRequest(BaseModel):
    motivo: str = Field(..., min_length=3, max_length=500)

    @field_validator("motivo")
    @classmethod
    def clean_motivo(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Debe especificar un motivo de observación (mínimo 3 caracteres).")
        return cleaned


class OrdenTrabajoResumenResponse(BaseModel):
    id: int
    codigo_ot: str
    planificacion_tarea_id: int | None
    activo_id: int | None
    area_zona: str | None
    codigo_interno_equipo: str | None
    unidad_ref: str | None
    cantidad_unidades: int | None
    tipo_mantenimiento: TipoMantenimiento
    fecha_emision: date
    fecha_inicio: datetime | None
    fecha_fin: datetime | None
    tiempo_real_min: int | None
    estado: EstadoOT
    realizado_por_id: int | None
    aprobado_por_id: int | None
    aprobado_at: datetime | None
    verificado_por_id: int | None
    verificado_at: datetime | None
    created_at: datetime
    updated_at: datetime
    activo: ActivoResumenResponse | None = None
    realizado_por: ResponsableResumenResponse | None = None
    aprobado_por: ResponsableResumenResponse | None = None
    verificado_por: ResponsableResumenResponse | None = None
    total_checklist: int = 0
    checklist_completadas: int = 0
    total_evidencias: int = 0

    model_config = ConfigDict(from_attributes=True)


class OTHistorialResponse(BaseModel):
    id: int
    ot_id: int
    usuario_id: int
    accion: str
    detalle: str
    created_at: datetime
    usuario: ResponsableResumenResponse | None = None

    model_config = ConfigDict(from_attributes=True)


class OrdenTrabajoDetalleResponse(BaseModel):
    id: int
    codigo_ot: str
    planificacion_tarea_id: int | None
    activo_id: int | None
    area_zona: str | None
    codigo_interno_equipo: str | None
    unidad_ref: str | None
    cantidad_unidades: int | None
    tipo_mantenimiento: TipoMantenimiento
    fecha_emision: date
    fecha_inicio: datetime | None
    fecha_fin: datetime | None
    tiempo_real_min: int | None
    reporte_trabajo: str | None
    observaciones_mtto: str | None
    observaciones_produccion: str | None
    estado: EstadoOT
    realizado_por_id: int | None
    aprobado_por_id: int | None
    aprobado_at: datetime | None
    verificado_por_id: int | None
    verificado_at: datetime | None
    firma_realizado_img: str | None = None
    firma_aprobado_img: str | None = None
    firma_verificado_img: str | None = None
    conciliacion_piezas: list[dict[str, str]] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    activo: ActivoResumenResponse | None = None
    realizado_por: ResponsableResumenResponse | None = None
    aprobado_por: ResponsableResumenResponse | None = None
    verificado_por: ResponsableResumenResponse | None = None
    checklist_items: list[OTChecklistItemResponse] = Field(default_factory=list)
    evidencias: list[OTEvidenciaResponse] = Field(default_factory=list)
    historial: list[OTHistorialResponse] = Field(default_factory=list)
    asignados_ids: list[int] = Field(
        default_factory=list,
        description="IDs de todos los usuarios asignados a las actividades de la OT (técnicos y/o jefe).",
    )

    model_config = ConfigDict(from_attributes=True)
