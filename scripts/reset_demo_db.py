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

from backend.core.config import BACKEND_DIR, get_settings
from backend.core.database import create_db_engine, create_tables, make_session_factory
from backend.models import AuditLog, Customer, FollowupLog, User
from backend.seed_data import BASE_DATE, seed_database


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


def rebuild(path):
    settings = get_settings()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(prefix=".crm-reset-", suffix=".db", dir=path.parent, delete=False)
    temporary = Path(handle.name)
    handle.close()
    backup = None
    try:
        temporary_settings = settings.model_copy(update={"database_url": "sqlite:///" + temporary.as_posix()})
        engine = create_db_engine(temporary_settings)
        try:
            create_tables(engine)
            with make_session_factory(engine)() as session:
                seed_database(session)
                session.commit()
                counts = {key: session.scalar(select(func.count()).select_from(model)) for key, model in (
                    ("users", User), ("customers", Customer), ("followups", FollowupLog), ("audit_logs", AuditLog),
                )}
                if counts != {"users": 18, "customers": 150, "followups": 540, "audit_logs": 36}:
                    raise ValueError(f"新库数量校验失败：{counts}")
        finally:
            engine.dispose()
        if path.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            backup = path.with_name(f"{path.name}.bak-{stamp}")
            # Backup via SQLite API includes committed WAL pages, not just the file.
            with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as source:
                with closing(sqlite3.connect(backup)) as destination:
                    source.backup(destination)
            # Refuse to replace a live WAL database. Stop all processes first.
            for suffix in ("-wal", "-shm"):
                sibling = Path(str(path) + suffix)
                if sibling.exists():
                    raise ValueError("检测到 WAL/SHM 文件；请先停止后端及数据库连接后再重置")
        temporary.replace(path)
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
