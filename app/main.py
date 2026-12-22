from datetime import datetime, timezone

from fastapi import APIRouter, FastAPI, Query, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from jose import JWTError

from sqlalchemy import text

from app.core.config import settings
from app.core.database import Base, SessionLocal, check_db_connection, engine
from app.core.security import decode_access_token
from app.core.storage import storage_service
from app.core.ws_manager import ws_manager
from app.modules.notificaciones.models import Notificacion, PushSubscription
from app.modules.ordenes_trabajo.models import OTHistorialCambio
from app.modules.activos.router import (
    activos_router,
    categorias_router,
    plan_maestro_router,
    ubicaciones_router,
)
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.auth.router import auth_router, usuarios_router
from app.modules.bitacora.router import bitacora_router
from app.modules.notificaciones.router import notificaciones_router
from app.modules.ordenes_trabajo.router import ot_router
from app.modules.planificacion.router import planificacion_router
from app.modules.reportes.router import reportes_router

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.PROJECT_VERSION,
    description=(
        "API REST y servicio de notificaciones en tiempo real para el Sistema de Gestión "
        "de Mantenimiento (CMMS) de ANDESFOODS."
    ),
    openapi_url=f"{settings.API_V1_PREFIX}/openapi.json",
    docs_url=f"{settings.API_V1_PREFIX}/docs",
    redoc_url=f"{settings.API_V1_PREFIX}/redoc",
)


@app.on_event("startup")
def ensure_runtime_schema() -> None:
    """Garantiza tablas y columnas de soporte (notificaciones, firmas de OT e historial)."""
    try:
        Base.metadata.create_all(
            bind=engine,
            tables=[Notificacion.__table__, PushSubscription.__table__, OTHistorialCambio.__table__],
        )
        with engine.begin() as conn:
            conn.execute(
                text(
                    "ALTER TABLE ordenes_trabajo "
                    "ADD COLUMN IF NOT EXISTS firma_realizado_img TEXT, "
                    "ADD COLUMN IF NOT EXISTS firma_aprobado_img TEXT, "
                    "ADD COLUMN IF NOT EXISTS firma_verificado_img TEXT"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE ot_tareas_checklist "
                    "ADD COLUMN IF NOT EXISTS planificacion_tarea_id INTEGER "
                    "REFERENCES planificacion_tareas(id) ON DELETE SET NULL"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE bitacora_mantenimiento "
                    "ADD COLUMN IF NOT EXISTS tiempo_acumulado_seg INTEGER NOT NULL DEFAULT 0, "
                    "ADD COLUMN IF NOT EXISTS inicio_tramo_at TIMESTAMPTZ, "
                    "ADD COLUMN IF NOT EXISTS en_pausa BOOLEAN NOT NULL DEFAULT FALSE"
                )
            )
    except Exception:
        pass

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api_v1_router = APIRouter(prefix=settings.API_V1_PREFIX)


@api_v1_router.get(
    "/health",
    tags=["Infraestructura"],
    summary="Verificar estado del servicio, PostgreSQL y MinIO (S3)",
)
def healthcheck() -> JSONResponse:
    db_status = "ok"
    minio_status = "ok"
    errors: dict[str, str] = {}

    try:
        check_db_connection()
    except Exception as exc:
        db_status = "error"
        errors["postgresql"] = str(exc)

    try:
        storage_service.check_connection()
    except Exception as exc:
        minio_status = "error"
        errors["minio"] = str(exc)

    is_healthy = db_status == "ok" and minio_status == "ok"
    http_code = status.HTTP_200_OK if is_healthy else status.HTTP_503_SERVICE_UNAVAILABLE

    payload: dict[str, object] = {
        "status": "healthy" if is_healthy else "degraded",
        "service": settings.PROJECT_NAME,
        "version": settings.PROJECT_VERSION,
        "components": {
            "postgresql": db_status,
            "minio": minio_status,
            "s3_bucket": settings.S3_BUCKET,
            "active_ws_connections": ws_manager.active_connections_count,
        },
    }
    if errors:
        payload["errors"] = errors

    return JSONResponse(status_code=http_code, content=payload)


def _authenticate_ws_token(raw_token: str | None) -> tuple[int, str, str | None] | None:
    """Valida el JWT del handshake WebSocket usando una sesión efímera de BD."""
    if not raw_token:
        return None
    token = raw_token.removeprefix("Bearer ").removeprefix("bearer ").strip()
    try:
        payload = decode_access_token(token)
        raw_uid = payload.get("usuario_id") or payload.get("sub")
        if raw_uid is None:
            return None
        usuario_id = int(raw_uid)
    except (JWTError, ValueError, TypeError):
        return None

    with SessionLocal() as db:
        usuario = db.get(Usuario, usuario_id)
        if usuario is None or not usuario.activo:
            return None
        rol_str = (
            usuario.rol.value if isinstance(usuario.rol, RolUsuario) else str(usuario.rol)
        )
        return (usuario.id, rol_str, usuario.codigo_tecnico)


@api_v1_router.websocket("/ws")
async def websocket_notifications(
    websocket: WebSocket,
    token: str | None = Query(default=None),
) -> None:
    """Canal WebSocket en tiempo real indexado por usuario_id y rol."""
    auth_header = websocket.headers.get("authorization")
    identity = _authenticate_ws_token(token or auth_header)
    if identity is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    usuario_id, rol_str, codigo_tecnico = identity
    await ws_manager.connect(websocket, usuario_id=usuario_id, rol=rol_str)
    try:
        await websocket.send_json(
            {
                "event": "ws.connected",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "usuario_id": usuario_id,
                "rol": rol_str,
                "codigo_tecnico": codigo_tecnico,
            }
        )
        while True:
            message = await websocket.receive_text()
            if message.strip().lower() in ("ping", '{"type":"ping"}', '{"event":"ping"}'):
                await websocket.send_json(
                    {
                        "event": "ws.pong",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                )
    except WebSocketDisconnect:
        pass
    finally:
        ws_manager.disconnect(websocket)


api_v1_router.include_router(auth_router)
api_v1_router.include_router(usuarios_router)
api_v1_router.include_router(ubicaciones_router)
api_v1_router.include_router(categorias_router)
api_v1_router.include_router(activos_router)
api_v1_router.include_router(plan_maestro_router)
api_v1_router.include_router(planificacion_router)
api_v1_router.include_router(ot_router)
api_v1_router.include_router(bitacora_router)
api_v1_router.include_router(notificaciones_router)
api_v1_router.include_router(reportes_router)
app.include_router(api_v1_router)


@app.get("/docs", include_in_schema=False)
def redirect_docs() -> RedirectResponse:
    """Atajo conveniente en desarrollo local hacia /api/v1/docs."""
    return RedirectResponse(url=f"{settings.API_V1_PREFIX}/docs")
