"""Rebuild deterministic demo data, preserving a timestamped backup of the old DB.

Stop FastAPI and other database writers before running. Uses the configured
DATABASE_URL by default; --database-url allows an explicit SQLite file.
"""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from backend.core.config import BACKEND_DIR, Settings, get_settings
from backend.core.database import create_db_engine, create_tables, make_session_factory
from backend.models import AuditLog, Customer, FollowupLog, User
from backend.seed_data import BASE_DATE, DEMO_USERS, TOTAL_AUDIT_LOGS, TOTAL_CUSTOMERS, TOTAL_FOLLOWUPS, seed_database


def database_path(database_url):
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise ValueError("重置仅支持显式 SQLite 文件数据库")
    path = Path(url.database).expanduser()
    if not path.is_absolute():
        path = BACKEND_DIR / path
    path = path.resolve()
    if path.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
        raise ValueError("数据库文件扩展名必须为 .db、.sqlite 或 .sqlite3")
    if path.exists() and not path.is_file():
        raise ValueError("数据库目标必须为文件")
    return path


def copy_database(source_path, destination_path):
    def reject_busy(status, remaining, total):
        if status in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
            raise ValueError("数据库仍在使用，请先停止后端及其他数据库连接")

    with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(destination_path)) as destination:
            source.backup(destination, progress=reject_busy)


def rebuild(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(prefix=".crm-reset-", suffix=".db", dir=path.parent, delete=False)
    temporary = Path(handle.name)
    handle.close()
    backup = None
    try:
        temporary_settings = Settings(
            database_url="sqlite:///" + temporary.as_posix(), host="127.0.0.1", port=8000, _env_file=None,
        )
        engine = create_db_engine(temporary_settings)
        try:
            create_tables(engine)
            with make_session_factory(engine)() as session:
                seed_database(session)
                session.commit()
                counts = {key: session.scalar(select(func.count()).select_from(model)) for key, model in (
                    ("users", User), ("customers", Customer), ("followups", FollowupLog), ("audit_logs", AuditLog),
                )}
                expected = {"users": len(DEMO_USERS), "customers": TOTAL_CUSTOMERS,
                            "followups": TOTAL_FOLLOWUPS, "audit_logs": TOTAL_AUDIT_LOGS}
                if counts != expected:
                    raise ValueError(f"新库数量校验失败：{counts}")
        finally:
            engine.dispose()
        if path.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            backup = path.with_name(f"{path.name}.bak-{stamp}")
            # Backup via SQLite API includes committed WAL pages, not just the file.
            copy_database(path, backup)
            # Refuse to replace a live WAL database. Stop all processes first.
            for suffix in ("-wal", "-shm"):
                sibling = Path(str(path) + suffix)
                if sibling.exists():
                    raise ValueError("检测到 WAL/SHM 文件；请先停止后端及数据库连接后再重置")
        try:
            temporary.replace(path)
        except PermissionError as exc:
            if not backup or getattr(exc, "winerror", None) not in {5, 32}:
                raise
            # A Windows file handle can block renaming while SQLite can still
            # replace the database inside its own atomic write transaction.
            copy_database(temporary, path)
        return {"ok": True, "database": str(path), "backup": str(backup) if backup else None,
                "baseline_date": BASE_DATE.isoformat(), "counts": counts}
    finally:
        if temporary.exists():
            temporary.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="非交互确认重建演示库（先停止后端）")
    parser.add_argument("--database-url", help="覆盖 DATABASE_URL，仅接受 SQLite 文件")
    arguments = parser.parse_args()
    try:
        path = database_path(arguments.database_url or get_settings().database_url)
        if not arguments.yes:
            if not sys.stdin.isatty():
                raise ValueError("非交互环境请使用 --yes 明确确认；操作前先停止后端")
            if input(f"重建 {path} 并备份旧库？输入 RESET 继续：").strip() != "RESET":
                print("已取消")
                return 0
        result = rebuild(path)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
