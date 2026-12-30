from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.config import BACKEND_DIR, Settings


class Base(DeclarativeBase):
    pass


def create_db_engine(settings: Settings, *, read_only: bool = False) -> Engine:
    url = make_url(settings.database_url)
    is_memory = url.database in (None, "", ":memory:")
    options = {"connect_args": {"check_same_thread": False, "timeout": 30}}
    if is_memory:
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
    def configure_sqlite(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=30000")
        if read_only:
            cursor.execute("PRAGMA query_only=ON")
        elif not is_memory:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

    return engine


def create_tables(engine: Engine) -> None:
    import backend.models  # noqa: F401 -- register all mappings
    from backend.core.migrate_v2 import migrate_v2
    from backend.core.migrate_v3 import migrate_v3
    from backend.core.product_config import default_template, get_product, resolve_name
    from backend.services.templates import apply_product

    migrate_v2(engine)
    migrate_v3(engine)
    Base.metadata.create_all(engine)
    # create_all does not alter existing tables.
    if engine.dialect.name == "sqlite":
        with engine.begin() as connection:
            columns = {column["name"] for column in inspect(connection).get_columns("audit_logs")}
            if "changes_json" not in columns:
                connection.execute(text("ALTER TABLE audit_logs ADD COLUMN changes_json TEXT"))
            if "switch_token_id" not in columns:
                connection.execute(text("ALTER TABLE audit_logs ADD COLUMN switch_token_id VARCHAR(36)"))
            connection.execute(text("UPDATE customers SET last_followup_at = created_at WHERE last_followup_at IS NULL"))
    with Session(engine) as session:
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        if not session.execute(text("SELECT 1 FROM app_settings")).first():
            apply_product(session, default_template())
        product = get_product(session)
        if product.template_code == "ai_solution":
            session.execute(text("""
                UPDATE users SET name='AI综合专家', job_title='AI综合专家'
                WHERE user_id='generalist' AND role='ai_generalist'
                  AND (name<>'AI综合专家' OR job_title<>'AI综合专家')
            """))
        linkage = product.rules.high_priority_linkage
        if product.features.enable_high_priority_tags and linkage.allow_custom_note:
            priority = resolve_name(product.items("priority"), linkage.priority_code, "高优先级")
            tag = resolve_name(product.items("high_priority_tag"), linkage.custom_tag_code, "自定义标签")
            session.execute(text("""
                UPDATE customers SET high_priority_tags=json_insert(high_priority_tags, '$[#]', :tag)
                WHERE priority=:priority AND length(trim(high_priority_note))>0
                  AND NOT EXISTS (SELECT 1 FROM json_each(high_priority_tags) WHERE value=:tag)
            """), {"priority": priority, "tag": tag})
        session.commit()


def make_session_factory(engine: Engine):
    return sessionmaker(bind=engine, expire_on_commit=False)
