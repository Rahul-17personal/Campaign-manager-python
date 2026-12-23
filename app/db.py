from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from app.config import settings

class Base(DeclarativeBase):
    pass

url = settings.database_url
connect_args = {"check_same_thread": False, "timeout": 30} if url.startswith("sqlite") else {}
if url.startswith("sqlite:///"):
    path = url.replace("sqlite:///", "", 1)
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    url,
    pool_pre_ping=True,
    connect_args=connect_args,
    pool_recycle=1800,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

def init_db() -> None:
    """Apply versioned Alembic migrations. Do not use create_all in application startup."""
    if not settings.auto_migrate_enabled:
        return
    from alembic import command
    from alembic.config import Config
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
    command.upgrade(config, "head")

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
