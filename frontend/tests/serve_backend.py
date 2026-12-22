"""An isolated demo API for browser smoke tests; never uses the live database."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.core.config import Settings
from backend.core.database import create_tables
from backend.main import create_app
from backend.seed_data import seed_database


if __name__ == "__main__":
    with TemporaryDirectory(prefix="crm-browser-") as directory:
        settings = Settings(
            database_url=f"sqlite:///{Path(directory).as_posix()}/test.db",
            host="127.0.0.1", port=18001, demo_auth_enabled=True, _env_file=None,
        )
        app = create_app(settings)
        create_tables(app.state.engine)
        with app.state.session_factory() as session:
            seed_database(session)
            session.commit()
        uvicorn.run(app, host=settings.host, port=settings.port)
