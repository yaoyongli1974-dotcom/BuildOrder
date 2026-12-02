from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings

_is_sqlite = settings.DATABASE_URL.startswith("sqlite")

if _is_sqlite:
    engine = create_engine(
        settings.DATABASE_URL,
        connect_args={"check_same_thread": False},
        pool_pre_ping=True,
    )

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.close()
else:
    _pool_size = max(1, int(settings.DB_POOL_SIZE))
    _max_overflow = max(0, int(settings.DB_MAX_OVERFLOW))
    engine = create_engine(
        settings.DATABASE_URL,
        pool_pre_ping=True,
        pool_size=_pool_size,
        max_overflow=_max_overflow,
        pool_timeout=max(1, int(settings.DB_POOL_TIMEOUT)),
        pool_recycle=1800,
        # 防止单个慢查询/锁等待无限占用连接池；生产可通过 DB 参数覆盖更严格值。
        connect_args={"options": (
            f"-c statement_timeout={max(1, int(settings.DB_STATEMENT_TIMEOUT_MS))} "
            f"-c lock_timeout={max(1, int(settings.DB_LOCK_TIMEOUT_MS))} "
            "-c idle_in_transaction_session_timeout=60000")},
    )

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """仅用于首次开发引导；正式环境使用 alembic upgrade head。"""
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
