from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings

engine = create_engine(
    settings.sqlalchemy_database_url,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


class Base(DeclarativeBase):
    """Clase base declarativa para todos los modelos SQLAlchemy."""


def get_db() -> Generator[Session, None, None]:
    """Dependencia FastAPI que provee una sesión de BD por petición."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db_connection() -> bool:
    """Verifica conectividad activa contra PostgreSQL."""
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return True
