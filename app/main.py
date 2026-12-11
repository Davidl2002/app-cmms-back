from fastapi import APIRouter, FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from app.core.config import settings
from app.core.database import check_db_connection
from app.core.storage import storage_service
from app.modules.activos.router import (
    activos_router,
    categorias_router,
    plan_maestro_router,
    ubicaciones_router,
)
from app.modules.auth.router import auth_router, usuarios_router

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
        },
    }
    if errors:
        payload["errors"] = errors

    return JSONResponse(status_code=http_code, content=payload)


api_v1_router.include_router(auth_router)
api_v1_router.include_router(usuarios_router)
api_v1_router.include_router(ubicaciones_router)
api_v1_router.include_router(categorias_router)
api_v1_router.include_router(activos_router)
api_v1_router.include_router(plan_maestro_router)
app.include_router(api_v1_router)


@app.get("/docs", include_in_schema=False)
def redirect_docs() -> RedirectResponse:
    """Atajo conveniente en desarrollo local hacia /api/v1/docs."""
    return RedirectResponse(url=f"{settings.API_V1_PREFIX}/docs")
