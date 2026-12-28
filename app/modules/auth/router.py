from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_roles
from app.modules.auth import service
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.auth.schemas import (
    LoginRequest,
    OAuth2TokenResponse,
    TecnicoSelectResponse,
    TokenResponse,
    UsuarioCreate,
    UsuarioEstadoUpdate,
    UsuarioPasswordUpdate,
    UsuarioResponse,
    UsuarioUpdate,
)

auth_router = APIRouter(prefix="/auth", tags=["Autenticación"])
usuarios_router = APIRouter(prefix="/usuarios", tags=["Usuarios"])

SuperAdminDep = Annotated[Usuario, Depends(require_roles([RolUsuario.SUPERADMIN]))]
AdminOrSuperDep = Annotated[
    Usuario,
    Depends(require_roles([RolUsuario.SUPERADMIN, RolUsuario.ADMIN])),
]


@auth_router.post(
    "/login",
    response_model=TokenResponse,
    summary="Iniciar sesión (JSON para Frontend React)",
)
def login(
    credentials: LoginRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    usuario = service.authenticate_user(db, credentials.email, credentials.password)
    return service.build_token_response(usuario)


@auth_router.post(
    "/token",
    response_model=OAuth2TokenResponse,
    summary="Obtener token OAuth2 (botón Authorize de Swagger UI)",
)
def login_swagger_oauth2(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[Session, Depends(get_db)],
) -> OAuth2TokenResponse:
    usuario = service.authenticate_user(db, form_data.username, form_data.password)
    token_data = service.build_token_response(usuario)
    return OAuth2TokenResponse(
        access_token=token_data.access_token,
        token_type=token_data.token_type,
    )


@auth_router.get(
    "/me",
    response_model=UsuarioResponse,
    summary="Obtener perfil del usuario autenticado",
)
def get_me(
    current_user: Annotated[Usuario, Depends(get_current_user)],
) -> Usuario:
    return current_user


@usuarios_router.get(
    "/tecnicos",
    response_model=list[TecnicoSelectResponse],
    summary="Listar técnicos activos para selectores de asignación",
)
def get_tecnicos_activos(
    _current_user: Annotated[Usuario, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[Usuario]:
    return service.list_tecnicos_activos(db)


@usuarios_router.get(
    "",
    response_model=list[UsuarioResponse],
    summary="Listar todos los usuarios (solo SUPERADMIN)",
)
def get_usuarios(
    _current_user: SuperAdminDep,
    db: Annotated[Session, Depends(get_db)],
    rol: Annotated[RolUsuario | None, Query(description="Filtrar por rol")] = None,
    activo: Annotated[bool | None, Query(description="Filtrar por estado activo")] = None,
    q: Annotated[str | None, Query(description="Buscar por nombre, correo o código")] = None,
) -> list[Usuario]:
    return service.list_usuarios(db, rol=rol, activo=activo, q=q)


@usuarios_router.get(
    "/{usuario_id}",
    response_model=UsuarioResponse,
    summary="Obtener detalle de un usuario por ID (solo SUPERADMIN)",
)
def get_usuario(
    usuario_id: int,
    _current_user: SuperAdminDep,
    db: Annotated[Session, Depends(get_db)],
) -> Usuario:
    return service.get_usuario_or_404(db, usuario_id)


@usuarios_router.post(
    "",
    response_model=UsuarioResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear nuevo usuario (solo SUPERADMIN)",
)
def create_usuario(
    payload: UsuarioCreate,
    _current_user: SuperAdminDep,
    db: Annotated[Session, Depends(get_db)],
) -> Usuario:
    return service.create_usuario(db, payload)


@usuarios_router.patch(
    "/{usuario_id}",
    response_model=UsuarioResponse,
    summary="Actualizar datos de un usuario (solo SUPERADMIN)",
)
def update_usuario(
    usuario_id: int,
    payload: UsuarioUpdate,
    current_user: SuperAdminDep,
    db: Annotated[Session, Depends(get_db)],
) -> Usuario:
    return service.update_usuario(
        db,
        usuario_id=usuario_id,
        data=payload,
        acting_user_id=current_user.id,
    )


@usuarios_router.patch(
    "/{usuario_id}/password",
    response_model=UsuarioResponse,
    summary="Cambiar contraseña de un usuario (solo SUPERADMIN)",
)
def update_usuario_password(
    usuario_id: int,
    payload: UsuarioPasswordUpdate,
    _current_user: SuperAdminDep,
    db: Annotated[Session, Depends(get_db)],
) -> Usuario:
    return service.change_usuario_password(db, usuario_id=usuario_id, new_password=payload.new_password)


@usuarios_router.patch(
    "/{usuario_id}/estado",
    response_model=UsuarioResponse,
    summary="Activar o desactivar lógicamente un usuario (solo SUPERADMIN)",
)
def update_usuario_estado(
    usuario_id: int,
    payload: UsuarioEstadoUpdate,
    current_user: SuperAdminDep,
    db: Annotated[Session, Depends(get_db)],
) -> Usuario:
    return service.set_usuario_activo(
        db,
        usuario_id=usuario_id,
        activo=payload.activo,
        acting_user_id=current_user.id,
    )
