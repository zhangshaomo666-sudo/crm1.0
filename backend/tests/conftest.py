"""Every test gets a fresh in-memory database and the real HTTP application."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from backend.core.config import Settings
from backend.main import create_app
from backend.models import Customer, Department, Role, User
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


@pytest.fixture
def legacy_chairman(db):
    """Exercise the existing decision-maker policy without seeding the account."""
    user = User(user_id="chairman", name="决策层测试账号", job_title="董事长",
                role=Role.DECISION_MAKER, department_id="root")
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def outside_salesperson(db):
    """Keep testing non-sales-department targets despite the slimmer demo roster."""
    user = User(user_id="outside_sales", name="跨部门测试账号", job_title="客户经理",
                role=Role.SALESPERSON, department_id="operations")
    db.add(user)
    db.commit()
    return user.user_id


@pytest.fixture
def sales_subdepartment(db):
    """Keep the descendant traversal test independent of the demo org chart."""
    department_id = "test_sales_group"
    db.add(Department(department_id=department_id, name="销售子部门", parent_id="sales"))
    db.flush()
    db.get(User, "sales_b").department_id = department_id
    db.execute(update(Customer).where(Customer.owner_id == "sales_b").values(department_id=department_id))
    db.commit()
    return department_id
