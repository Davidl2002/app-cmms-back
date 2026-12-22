import re

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash, verify_password
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.auth.schemas import (
    TokenResponse,
    UsuarioCreate,
    UsuarioResponse,
    UsuarioUpdate,
)


def authenticate_user(db: Session, email: str, password: str) -> Usuario:
    """Valida correo, contraseña bcrypt y estado activo del usuario."""
    stmt = select(Usuario).where(func.lower(Usuario.email) == email.strip().lower())
    usuario = db.scalar(stmt)

    if usuario is None or not verify_password(password, usuario.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Correo electrónico o contraseña incorrectos.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not usuario.activo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La cuenta de usuario está desactivada. Contacte al administrador.",
        )

    return usuario


def build_token_response(usuario: Usuario) -> TokenResponse:
    """Construye la respuesta de inicio de sesión con JWT y perfil de usuario."""
    rol_str = usuario.rol.value if isinstance(usuario.rol, RolUsuario) else str(usuario.rol)
    token = create_access_token(
        usuario_id=usuario.id,
        rol=rol_str,
        codigo_tecnico=usuario.codigo_tecnico,
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=settings.JWT_EXPIRE_MINUTES * 60,
        usuario=UsuarioResponse.model_validate(usuario),
    )


def list_tecnicos_activos(db: Session) -> list[Usuario]:
    """Devuelve el listado ligero de técnicos y jefes de mantenimiento activos para asignación."""
    stmt = (
        select(Usuario)
        .where(
            Usuario.activo.is_(True),
            Usuario.rol.in_([RolUsuario.TECNICO, RolUsuario.ADMIN]),
        )
        .order_by(Usuario.codigo_tecnico.asc().nulls_last(), Usuario.nombre_completo.asc())
    )
    return list(db.scalars(stmt).all())


def list_usuarios(
    db: Session,
    rol: RolUsuario | None = None,
    activo: bool | None = None,
    q: str | None = None,
) -> list[Usuario]:
    """Lista usuarios con filtros opcionales de rol, estado activo y búsqueda textual."""
    stmt = select(Usuario)

    if rol is not None:
        stmt = stmt.where(Usuario.rol == rol)
    if activo is not None:
        stmt = stmt.where(Usuario.activo.is_(activo))
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Usuario.nombre_completo.ilike(pattern),
                Usuario.email.ilike(pattern),
                Usuario.codigo_tecnico.ilike(pattern),
            )
        )

    stmt = stmt.order_by(Usuario.id.asc())
    return list(db.scalars(stmt).all())


def get_usuario_or_404(db: Session, usuario_id: int) -> Usuario:
    usuario = db.get(Usuario, usuario_id)
    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Usuario con id {usuario_id} no encontrado.",
        )
    return usuario


def _ensure_unique_fields(
    db: Session,
    email: str | None = None,
    codigo_tecnico: str | None = None,
    exclude_id: int | None = None,
) -> None:
    if email is not None:
        email_stmt = select(Usuario).where(func.lower(Usuario.email) == email.lower())
        if exclude_id is not None:
            email_stmt = email_stmt.where(Usuario.id != exclude_id)
        if db.scalar(email_stmt) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ya existe un usuario registrado con el correo '{email}'.",
            )

    if codigo_tecnico is not None:
        code_stmt = select(Usuario).where(
            func.upper(Usuario.codigo_tecnico) == codigo_tecnico.upper()
        )
        if exclude_id is not None:
            code_stmt = code_stmt.where(Usuario.id != exclude_id)
        if db.scalar(code_stmt) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El código de técnico '{codigo_tecnico}' ya está asignado a otro usuario.",
            )


def _generate_next_codigo_tecnico(db: Session) -> str:
    """Autogenera el siguiente código de técnico (T1, T2, T3...) cuando se omite."""
    db.execute(text("SELECT pg_advisory_xact_lock(100001)"))
    existing_codes = db.scalars(
        select(Usuario.codigo_tecnico).where(Usuario.codigo_tecnico.is_not(None))
    ).all()
    max_num = 0
    for code in existing_codes:
        m = re.match(r"^T(\d+)$", (code or "").strip().upper())
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"T{max_num + 1}"


def create_usuario(db: Session, data: UsuarioCreate) -> Usuario:
    """Crea un nuevo usuario validando unicidad de email y autogenerando codigo_tecnico si aplica."""
    final_codigo_tecnico = data.codigo_tecnico
    if data.rol == RolUsuario.TECNICO and not final_codigo_tecnico:
        final_codigo_tecnico = _generate_next_codigo_tecnico(db)

    _ensure_unique_fields(db, email=data.email, codigo_tecnico=final_codigo_tecnico)

    nuevo_usuario = Usuario(
        nombre_completo=data.nombre_completo,
        email=data.email,
        password_hash=get_password_hash(data.password),
        rol=data.rol,
        codigo_tecnico=final_codigo_tecnico,
        especialidad=data.especialidad,
        activo=data.activo,
    )
    db.add(nuevo_usuario)
    db.commit()
    db.refresh(nuevo_usuario)
    return nuevo_usuario


def update_usuario(
    db: Session,
    usuario_id: int,
    data: UsuarioUpdate,
    acting_user_id: int,
) -> Usuario:
    """Actualiza datos del usuario protegiendo contra auto-desactivación o auto-degradación."""
    usuario = get_usuario_or_404(db, usuario_id)
    changes = data.model_dump(exclude_unset=True)

    if usuario.id == acting_user_id:
        if changes.get("activo") is False:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No puedes desactivar tu propia cuenta activa.",
            )
        if "rol" in changes and changes["rol"] != RolUsuario.SUPERADMIN:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No puedes quitarte el rol SUPERADMIN a ti mismo.",
            )

    _ensure_unique_fields(
        db,
        email=changes.get("email"),
        codigo_tecnico=changes.get("codigo_tecnico"),
        exclude_id=usuario.id,
    )

    for field, value in changes.items():
        setattr(usuario, field, value)

    db.commit()
    db.refresh(usuario)
    return usuario


def change_usuario_password(db: Session, usuario_id: int, new_password: str) -> Usuario:
    """Actualiza la contraseña de un usuario generando un hash bcrypt compatible con pgcrypto."""
    usuario = get_usuario_or_404(db, usuario_id)
    usuario.password_hash = get_password_hash(new_password)
    db.commit()
    db.refresh(usuario)
    return usuario


def set_usuario_activo(
    db: Session,
    usuario_id: int,
    activo: bool,
    acting_user_id: int,
) -> Usuario:
    """Activa o desactiva lógicamente (activo = TRUE/FALSE) una cuenta de usuario."""
    if usuario_id == acting_user_id and not activo:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No puedes desactivar tu propia cuenta activa.",
        )

    usuario = get_usuario_or_404(db, usuario_id)
    usuario.activo = activo
    db.commit()
    db.refresh(usuario)
    return usuario
