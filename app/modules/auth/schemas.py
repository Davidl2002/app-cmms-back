from datetime import datetime
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.auth.models import RolUsuario

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not EMAIL_REGEX.match(cleaned):
        raise ValueError("Formato de correo electrónico inválido.")
    return cleaned


def _normalize_optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class LoginRequest(BaseModel):
    email: str = Field(..., max_length=120, examples=["superadmin@andesfoods.ec"])
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class UsuarioResponse(BaseModel):
    id: int
    codigo_tecnico: str | None
    nombre_completo: str
    email: str
    rol: RolUsuario
    especialidad: str | None
    activo: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TecnicoSelectResponse(BaseModel):
    """Vista ligera de responsables operativos activos (técnicos y jefatura) para asignación."""

    id: int
    codigo_tecnico: str | None
    nombre_completo: str
    rol: RolUsuario
    especialidad: str | None

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(..., description="Tiempo de expiración del token en segundos")
    usuario: UsuarioResponse


class OAuth2TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UsuarioCreate(BaseModel):
    nombre_completo: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    rol: RolUsuario = RolUsuario.TECNICO
    codigo_tecnico: str | None = Field(default=None, max_length=15)
    especialidad: str | None = Field(default=None, max_length=50)
    activo: bool = True

    @field_validator("nombre_completo")
    @classmethod
    def clean_nombre(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("El nombre completo debe tener al menos 2 caracteres.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)

    @field_validator("codigo_tecnico")
    @classmethod
    def clean_codigo(cls, value: str | None) -> str | None:
        cleaned = _normalize_optional_str(value)
        return cleaned.upper() if cleaned else None

    @field_validator("especialidad")
    @classmethod
    def clean_especialidad(cls, value: str | None) -> str | None:
        cleaned = _normalize_optional_str(value)
        return cleaned.upper() if cleaned else None


class UsuarioUpdate(BaseModel):
    nombre_completo: str | None = Field(default=None, min_length=2, max_length=120)
    email: str | None = Field(default=None, max_length=120)
    rol: RolUsuario | None = None
    codigo_tecnico: str | None = Field(default=None, max_length=15)
    especialidad: str | None = Field(default=None, max_length=50)
    activo: bool | None = None

    @field_validator("nombre_completo")
    @classmethod
    def clean_nombre(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("El nombre completo debe tener al menos 2 caracteres.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _normalize_email(value)

    @field_validator("codigo_tecnico")
    @classmethod
    def clean_codigo(cls, value: str | None) -> str | None:
        cleaned = _normalize_optional_str(value)
        return cleaned.upper() if cleaned else None

    @field_validator("especialidad")
    @classmethod
    def clean_especialidad(cls, value: str | None) -> str | None:
        cleaned = _normalize_optional_str(value)
        return cleaned.upper() if cleaned else None


class UsuarioPasswordUpdate(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)


class UsuarioEstadoUpdate(BaseModel):
    activo: bool
