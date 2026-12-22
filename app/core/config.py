from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BASE_DIR / ".env"


class Settings(BaseSettings):
    """Configuración centralizada validada desde variables de entorno (.env)."""

    PROJECT_NAME: str = "CMMS ANDESFOODS API"
    PROJECT_VERSION: str = "1.0.0"
    API_V1_PREFIX: str = "/api/v1"

    # Base de datos (PostgreSQL)
    DATABASE_URL: str

    # Almacenamiento S3 / MinIO
    S3_ENDPOINT: str
    S3_PUBLIC_ENDPOINT: str | None = None
    S3_BUCKET: str = "evidencias-mtto"
    S3_ACCESS_KEY: str
    S3_SECRET_KEY: str
    S3_REGION: str = "us-east-1"
    S3_PRESIGNED_EXPIRES_SECONDS: int = 3600

    # Seguridad JWT
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 10080

    # CORS Frontend
    FRONTEND_URL: str = "http://localhost:5173"

    # Web Push (VAPID)
    VAPID_PUBLIC_KEY: str = ""
    VAPID_PRIVATE_KEY: str = ""
    VAPID_SUBJECT: str = "mailto:admin.mtto@andesfoods.ec"

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @property
    def sqlalchemy_database_url(self) -> str:
        """Normaliza la URL para usar psycopg2 en SQLAlchemy 2.1+ sin alterar el .env."""
        if self.DATABASE_URL.startswith("postgres://"):
            return self.DATABASE_URL.replace("postgres://", "postgresql+psycopg2://", 1)
        if self.DATABASE_URL.startswith("postgresql://"):
            return self.DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)
        return self.DATABASE_URL

    @property
    def cors_origins(self) -> list[str]:
        """Permite definir uno o varios orígenes separados por coma en FRONTEND_URL."""
        origins = [origin.strip() for origin in self.FRONTEND_URL.split(",") if origin.strip()]
        return origins or ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
