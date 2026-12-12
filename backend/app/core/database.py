"""SQLAlchemy engine, pooled sessions and transaction-scoped dependency."""
from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import settings

_engine_kwargs = {"pool_pre_ping": True, "future": True}
database_url = settings.sqlalchemy_url
is_sqlite = database_url.drivername.startswith("sqlite")
if not is_sqlite:
    _engine_kwargs.update(pool_size=settings.DB_POOL_SIZE, max_overflow=settings.DB_MAX_OVERFLOW,
                          pool_recycle=settings.DB_POOL_RECYCLE)
else:
    _engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(database_url, **_engine_kwargs)

if is_sqlite:
    # Correct SAVEPOINT/transaction behaviour for pysqlite (used only by the test-suite).
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def _sqlite_connect(dbapi_conn, _):  # pragma: no cover
        dbapi_conn.isolation_level = None

    @event.listens_for(engine, "begin")
    def _sqlite_begin(conn):  # pragma: no cover
        conn.exec_driver_sql("BEGIN")
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """One session per request. Commits on success, rolls back on any exception."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
