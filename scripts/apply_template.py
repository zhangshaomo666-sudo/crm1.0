"""Validate or apply a CRM product template to a SQLite database."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import ValidationError as SchemaError
from sqlalchemy.exc import SQLAlchemyError
import yaml

from backend.core.config import Settings, get_settings
from backend.core.database import create_db_engine, create_tables, make_session_factory
from backend.core.product_config import _unique_json, read_template
from backend.services.templates import apply_product
from scripts.reset_demo_db import copy_database, database_path


def _run(path, template, stage_map, *, dry_run):
    # This path is resolved independently of the template, which never contains deployment settings.
    settings = Settings(database_url="sqlite:///" + path.as_posix(), host="127.0.0.1", port=8000, _env_file=None)
    engine = create_db_engine(settings)
    try:
        create_tables(engine)
        with make_session_factory(engine)() as session:
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            report = apply_product(session, template, stage_map, dry_run=dry_run)
            if not dry_run:
                session.commit()
            return report
    finally:
        engine.dispose()


def apply_file(path, template, stage_map, *, dry_run):
    with TemporaryDirectory(prefix="crm-template-") as directory:
        scratch = Path(directory) / "preview.sqlite3"
        if path.exists():
            copy_database(path, scratch)
        preview = _run(scratch, template, stage_map, dry_run=True)
    if dry_run:
        return preview
    backup = None
    if path.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = path.with_name(f"{path.stem}.template-{stamp}{path.suffix}")
        copy_database(path, backup)
    result = _run(path, template, stage_map, dry_run=False)
    result["backup"] = str(backup) if backup else None
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", required=True, type=Path, help="YAML 或 JSON 产品模板")
    parser.add_argument("--dry-run", action="store_true", help="在临时副本验证，不修改目标数据库")
    parser.add_argument("--stage-map", default="{}", help="旧阶段代码或名称到新阶段的 JSON 对象")
    parser.add_argument("--database-url", help="显式 SQLite 地址，省略时使用服务的数据库配置")
    args = parser.parse_args(argv)
    try:
        template = read_template(args.file)
        stage_map = json.loads(args.stage_map, object_pairs_hook=_unique_json)
        if not isinstance(stage_map, dict) or any(not isinstance(value, str) for value in stage_map.values()):
            raise ValueError("--stage-map 必须是字符串到字符串的 JSON 对象")
        path = database_path(args.database_url or get_settings().database_url)
        report = apply_file(path, template, stage_map, dry_run=args.dry_run)
    except SchemaError as exc:
        errors = [".".join(map(str, item["loc"])) + " " + item["msg"]
                  for item in exc.errors(include_input=False) if item["type"] != "extra_forbidden"]
        if len(errors) != exc.error_count():
            errors.append("含不支持的模板字段")
        print(json.dumps({"ok": False, "error": "；".join(errors)}, ensure_ascii=False))
        return 1
    except yaml.YAMLError:
        print(json.dumps({"ok": False, "error": "模板 YAML 格式无效"}, ensure_ascii=False))
        return 1
    except (OSError, ValueError, RuntimeError, SQLAlchemyError) as exc:
        error = "数据库模板操作失败，请检查数据库路径、锁及结构" if isinstance(exc, (OSError, SQLAlchemyError)) else str(exc)
        print(json.dumps({"ok": False, "error": error}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, **report}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
