"""An isolated demo API for browser smoke tests; never uses the live database."""

from pathlib import Path
import argparse
import sys
from tempfile import TemporaryDirectory

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.core.config import Settings
from backend.core.database import create_tables
from backend.core.product_config import DEFAULT_TEMPLATE, read_template
from backend.main import create_app
from backend.seed_data import seed_database
from backend.services.templates import apply_product


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--general-b2b", action="store_true", help="在隔离演示库启用通用 B2B 模板")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="crm-browser-") as directory:
        settings = Settings(
            database_url=f"sqlite:///{Path(directory).as_posix()}/test.db",
            host="127.0.0.1", port=18001, demo_auth_enabled=True, _env_file=None,
        )
        app = create_app(settings)
        create_tables(app.state.engine)
        with app.state.session_factory() as session:
            seed_database(session)
            if args.general_b2b:
                apply_product(session, read_template(DEFAULT_TEMPLATE.with_name("general_b2b.yaml")), {"delivery": "signed"})
            session.commit()
        uvicorn.run(app, host=settings.host, port=settings.port)
