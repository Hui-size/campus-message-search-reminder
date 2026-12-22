"""Engine lifecycle and transaction boundaries for persistent workspaces."""

from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import create_engine, event, inspect, update
from sqlalchemy.engine import Engine

from app.core.settings import Settings
from app.db.models import prepare_models
from app.db.tables import documents, metadata

UTC = timezone.utc


def as_db_time(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def as_iso(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    else:
        value = value.astimezone(UTC)
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Database:
    def __init__(self, settings: Settings):
        self.settings = settings
        connect_args = {}
        options = dict(future=True, pool_pre_ping=True)
        if settings.mode == "sqlite":
            connect_args = {"timeout": 30, "check_same_thread": False}
            options.update(connect_args=connect_args)
        else:
            options.update(pool_recycle=1800)
        self.engine: Engine = create_engine(settings.database_url, **options)
        if settings.mode == "sqlite":
            self._prepare_sqlite()
        else:
            @event.listens_for(self.engine, "connect")
            def mysql_utc(dbapi_connection, _record):
                cursor = dbapi_connection.cursor()
                cursor.execute("SET SESSION time_zone = '+00:00'")
                cursor.close()

            self._verify_mysql()
        self.recover_interrupted()

    def _prepare_sqlite(self) -> None:
        @event.listens_for(self.engine, "connect")
        def sqlite_pragmas(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

        metadata.create_all(self.engine)

    def _verify_mysql(self) -> None:
        prepare_models(self.engine)
        inspector = inspect(self.engine)
        actual = set(inspector.get_table_names())
        required = set(metadata.tables)
        missing = sorted(required - actual)
        if missing:
            raise RuntimeError("MySQL 缺少表，请先执行迁移：" + ", ".join(missing))
        for name, table in metadata.tables.items():
            columns = {column["name"] for column in inspector.get_columns(name)}
            absent = sorted(set(table.columns.keys()) - columns)
            if absent:
                raise RuntimeError(
                    f"MySQL 表 {name} 缺少列：" + ", ".join(absent)
                )

    @contextmanager
    def read(self):
        with self.engine.connect() as connection:
            yield connection

    @contextmanager
    def write(self):
        if self.engine.dialect.name == "sqlite":
            connection = self.engine.connect()
            try:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
            finally:
                connection.close()
        else:
            with self.engine.begin() as connection:
                yield connection

    def recover_interrupted(self) -> int:
        """Mark work interrupted by a process exit as retryable failure."""
        with self.write() as connection:
            result = connection.execute(
                update(documents)
                .where(documents.c.status.in_(("pending", "parsing", "indexing")))
                .values(
                    status="failed",
                    error_code="INTERRUPTED",
                    error_message="服务在处理中重启，请重试该批次",
                )
            )
            return result.rowcount or 0

    def dispose(self) -> None:
        self.engine.dispose()
