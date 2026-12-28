from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.config import BACKEND_DIR, Settings


class Base(DeclarativeBase):
    pass


def create_db_engine(settings: Settings, *, read_only: bool = False) -> Engine:
    url = make_url(settings.database_url)
    options = {"connect_args": {"check_same_thread": False}}
    if url.database in (None, "", ":memory:"):
        options["poolclass"] = StaticPool
    else:
        database_path = Path(url.database).expanduser()
        if not database_path.is_absolute():
            database_path = BACKEND_DIR / database_path
        if read_only:
            # SQLite URI mode=ro neither creates files nor permits writes.
            url = url.set(
                database=database_path.resolve().as_uri(),
                query={**url.query, "mode": "ro", "uri": "true"},
            )
        else:
            database_path.parent.mkdir(parents=True, exist_ok=True)
            url = url.set(database=str(database_path.resolve()))
    engine = create_engine(url, **options)

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        if read_only:
            cursor.execute("PRAGMA query_only=ON")
        cursor.close()

    return engine


def create_tables(engine: Engine) -> None:
    import backend.models  # noqa: F401 -- register all mappings
    from backend.core.migrate_v2 import migrate_v2

    migrate_v2(engine)
    Base.metadata.create_all(engine)
    # create_all deliberately does not alter existing tables. Keep the additive
    # demo migration here so an older SQLite database starts without data loss.
    if engine.dialect.name == "sqlite":
        with engine.begin() as connection:
            columns = {column["name"] for column in inspect(connection).get_columns("audit_logs")}
            if "changes_json" not in columns:
                connection.execute(text("ALTER TABLE audit_logs ADD COLUMN changes_json TEXT"))
            if "switch_token_id" not in columns:
                connection.execute(text("ALTER TABLE audit_logs ADD COLUMN switch_token_id VARCHAR(36)"))
            connection.execute(text("UPDATE customers SET last_followup_at = created_at WHERE last_followup_at IS NULL"))
            connection.execute(text("""
                UPDATE users SET name='AI综合专家', job_title='AI综合专家' WHERE role='ai_generalist'
                    AND (name<>'AI综合专家' OR job_title<>'AI综合专家')
            """))
            connection.execute(text("""
                UPDATE customers SET high_priority_tags=json_insert(high_priority_tags, '$[#]', '自定义')
                WHERE priority='高' AND length(trim(high_priority_note))>0
                    AND NOT EXISTS (SELECT 1 FROM json_each(high_priority_tags) WHERE value='自定义')
            """))


def make_session_factory(engine: Engine):
    return sessionmaker(bind=engine, expire_on_commit=False)
