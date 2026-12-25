"""Portable Skill configuration precedence and bounded AI result pages."""

import json
from pathlib import Path
from types import ModuleType

import pytest

from backend.tests.test_skill_package import remote_crm, package_env, run_query, successful_data, switched_env


ROOT = Path(__file__).resolve().parents[2]


def client_module(tmp_path):
    source = ROOT / "dist/crm-skill/scripts/crm_query.py"
    target = tmp_path / "scripts/crm_query.py"
    target.parent.mkdir()
    target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    module = ModuleType("isolated_crm_client")
    module.__file__ = str(target)
    exec(compile(target.read_text(encoding="utf-8"), str(target), "exec"), module.__dict__)
    return module, target.with_name("config.json")


def test_skill_address_precedence_and_default(tmp_path, monkeypatch):
    module, config = client_module(tmp_path)
    monkeypatch.delenv("CRM_API_BASE_URL", raising=False)
    assert module.resolve_base_url() == "http://192.168.3.10:8000"
    config.write_text(json.dumps({"api_base_url": "http://10.1.2.3:9000"}), encoding="utf-8")
    assert module.resolve_base_url() == "http://10.1.2.3:9000"
    monkeypatch.setenv("CRM_API_BASE_URL", "http://10.5.6.7:8000/")
    config.write_text("invalid JSON", encoding="utf-8")
    assert module.resolve_base_url() == "http://10.5.6.7:8000"
    monkeypatch.delenv("CRM_API_BASE_URL")
    with pytest.raises(module.QueryError, match="config.json"):
        module.resolve_base_url()


def test_skill_default_page_is_bounded_with_full_filtered_summary(remote_crm, package_env):
    package_env = switched_env(remote_crm, package_env, "ceo")
    result, payload = run_query(remote_crm, package_env, "search_customers", "--user-id", "ceo")
    data = successful_data(result, payload, "ceo")
    assert data["total"] == 150
    assert len(data["items"]) == 15
    assert data["summary"]["total_customers"] == 150
    assert data["summary"]["overdue_count"] >= 18
    assert 18 <= data["summary"]["need_support_count"] <= 22
    second, next_payload = run_query(remote_crm, package_env, "search_customers", "--user-id", "ceo", "--offset", "15")
    next_data = successful_data(second, next_payload, "ceo")
    assert not ({item["customer_id"] for item in data["items"]} & {item["customer_id"] for item in next_data["items"]})
    assert next_data["summary"] == data["summary"]
