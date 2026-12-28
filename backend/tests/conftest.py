"""Every test gets a fresh in-memory database and the real HTTP application."""

import pytest
from fastapi.testclient import TestClient

from backend.core.config import Settings
from backend.main import create_app
from backend.seed_data import seed_database


@pytest.fixture
def app():
    settings = Settings(
        database_url="sqlite://",
        host="127.0.0.1",
        port=8000,
        demo_auth_enabled=True,
        ai_role_switch_strict=False,  # Role-matrix tests isolate RBAC from token authentication.
        _env_file=None,
    )
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        with app.state.session_factory() as session:
            seed_database(session)
            session.commit()
        yield test_client


@pytest.fixture
def db(client, app):
    with app.state.session_factory() as session:
        yield session


@pytest.fixture
def auth():
    def headers(user_id):
        return {"X-User-Id": user_id}

    return headers
