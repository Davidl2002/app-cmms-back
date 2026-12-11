from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.modules.auth.models import RolUsuario, Usuario

# Configurado con ident="2a" para compatibilidad bidireccional con pgcrypto en PostgreSQL
pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto",
    bcrypt__ident="2a",
    bcrypt__rounds=10,
)

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_PREFIX}/auth/token",
    auto_error=True,
)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verifica una contraseña en texto plano contra un hash bcrypt ($2a$ / $2b$)."""
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """Genera un hash bcrypt $2a$ compatible con passlib y pgcrypto."""
    return pwd_context.hash(password)


def create_access_token(
    usuario_id: int,
    rol: str,
    codigo_tecnico: str | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Emite un token JWT firmado con usuario_id, rol y codigo_tecnico."""
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.JWT_EXPIRE_MINUTES))
    to_encode: dict[str, Any] = {
        "sub": str(usuario_id),
        "usuario_id": usuario_id,
        "rol": rol,
        "codigo_tecnico": codigo_tecnico,
        "iat": int(now.timestamp()),
        "exp": expire,
    }
    return jwt.encode(
        to_encode,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def decode_access_token(token: str) -> dict[str, Any]:
    """Decodifica y valida la firma y expiración del JWT."""
    return jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )


def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> Usuario:
    """Obtiene el usuario autenticado a partir del Bearer JWT y verifica que esté activo."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales inválidas o sesión expirada.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_access_token(token)
        raw_user_id = payload.get("usuario_id") or payload.get("sub")
        if raw_user_id is None:
            raise credentials_exception
        usuario_id = int(raw_user_id)
    except (JWTError, ValueError, TypeError):
        raise credentials_exception

    usuario = db.get(Usuario, usuario_id)
    if usuario is None:
        raise credentials_exception

    if not usuario.activo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La cuenta de usuario se encuentra desactivada.",
        )

    return usuario


def require_roles(allowed_roles: Sequence[RolUsuario | str]) -> Callable[..., Usuario]:
    """Dependencia RBAC para restringir rutas a una lista de roles permitidos."""
    normalized_roles = {
        role.value if isinstance(role, RolUsuario) else str(role).upper()
        for role in allowed_roles
    }

    def role_checker(
        current_user: Annotated[Usuario, Depends(get_current_user)],
    ) -> Usuario:
        user_role = (
            current_user.rol.value
            if isinstance(current_user.rol, RolUsuario)
            else str(current_user.rol).upper()
        )
        if user_role not in normalized_roles:
            roles_str = ", ".join(sorted(normalized_roles))
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permisos insuficientes. Se requiere uno de los roles: {roles_str}.",
            )
        return current_user

    return role_checker
