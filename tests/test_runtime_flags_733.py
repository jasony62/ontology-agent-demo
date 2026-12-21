"""#733：GET /api/health 的 runtime_flags 与团队 / 鉴权读面同源，且不泄露值。"""

import pytest
from fastapi.testclient import TestClient

import api.main as M
from domain_center import auth as domain_auth
from domain_center import team as domain_team

client = TestClient(M.app)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in (
        "ONTOLOGY_ENABLE_TEAM_P1",
        "ONTOLOGY_REMOTE_MODE",
        "ONTOLOGY_ADMIN_TOKEN",
        "ADMIN_TOKEN",
    ):
        monkeypatch.delenv(key, raising=False)


def test_health_runtime_flags_default():
    r = client.get("/api/health")
    assert r.status_code == 200
    flags = r.json()["runtime_flags"]
    assert flags == {
        "team_p1_enabled": False,
        "remote_mode": False,
        "admin_token_configured": False,
        "auth_mode": "local",
    }


def test_health_runtime_flags_team_p1_same_source(monkeypatch):
    monkeypatch.setenv("ONTOLOGY_ENABLE_TEAM_P1", "1")
    assert domain_team.team_p1_enabled() is True
    flags = client.get("/api/health").json()["runtime_flags"]
    assert flags["team_p1_enabled"] is True
    assert flags["team_p1_enabled"] == domain_team.team_p1_enabled()


def test_health_runtime_flags_remote_mode_with_token(monkeypatch):
    monkeypatch.setenv("ONTOLOGY_REMOTE_MODE", "1")
    monkeypatch.setenv("ONTOLOGY_ADMIN_TOKEN", "super-secret-token-value")
    r = client.get("/api/health")
    flags = r.json()["runtime_flags"]
    assert flags["remote_mode"] is True
    assert flags["admin_token_configured"] is True
    assert flags["auth_mode"] == "token"
    # 只报状态，不泄露令牌明文
    assert "super-secret-token-value" not in r.text


def test_health_runtime_flags_remote_missing_token(monkeypatch):
    monkeypatch.setenv("ONTOLOGY_REMOTE_MODE", "1")
    assert domain_auth.auth_mode() == "remote-missing-token"
    flags = client.get("/api/health").json()["runtime_flags"]
    assert flags["remote_mode"] is True
    assert flags["admin_token_configured"] is False
    assert flags["auth_mode"] == "remote-missing-token"
