"""Offline guards for the optional real-RAG MySQL Compose configuration."""

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]


def test_mysql_compose_defaults_to_offline_rag_and_supports_real_build():
    compose = yaml.safe_load((ROOT / "compose.mysql.yaml").read_text("utf8"))
    backend = compose["services"]["backend"]
    environment = backend["environment"]

    assert environment["RAG_MODE"] == "${RAG_MODE:-mock}"
    assert environment["MILVUS_URI"].startswith(
        "${MILVUS_URI:-http://host.docker.internal:19530}"
    )
    assert environment["RERANKER_PATH"] == "/models"
    assert backend["build"]["args"]["INSTALL_RAG"] == "${INSTALL_RAG:-0}"
    assert "host.docker.internal:host-gateway" in backend["extra_hosts"]

    model_mount = next(
        volume
        for volume in backend["volumes"]
        if isinstance(volume, dict) and volume.get("target") == "/models"
    )
    assert model_mount["source"] == "${RERANKER_DIR:-./deploy/empty-models}"
    assert model_mount["read_only"] is True
    assert (ROOT / "deploy/empty-models/.gitkeep").is_file()


def test_real_rag_dependencies_are_installed_only_when_requested():
    dockerfile = (ROOT / "deploy/backend.Dockerfile").read_text("utf8")
    assert "ARG INSTALL_RAG=0" in dockerfile
    assert 'if [ "$INSTALL_RAG" = "1" ]' in dockerfile
    assert "backend/app/rag/requirements.txt" in dockerfile

    example = (ROOT / ".env.mysql.example").read_text("utf8")
    assert "RAG_MODE=mock" in example
    assert "INSTALL_RAG=0" in example
    assert "RERANKER_DIR=./deploy/empty-models" in example

    ignored = (ROOT / ".gitignore").read_text("utf8")
    assert "backend/var/" in ignored
    assert "models/" in ignored


def test_health_checks_persistent_database_without_model_requests(tmp_path):
    from fastapi.testclient import TestClient
    from sqlalchemy.exc import OperationalError
    from unittest.mock import patch

    from app.core.settings import Settings
    from app.main import create_app

    app = create_app(settings=Settings(
        mode="sqlite",
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'health.db').as_posix()}",
        session_secret="deployment-health-test-secret-" * 2,
        storage_dir=tmp_path / "storage",
    ))
    with TestClient(app) as client:
        assert client.get("/healthz").json() == {
            "status": "ok", "database": "sqlite", "rag": "mock",
        }
        with patch.object(app.state.database, "read",
                          side_effect=OperationalError("private", {}, Exception())):
            failed = client.get("/healthz")
            assert failed.status_code == 503
            assert "private" not in failed.text
        assert "/healthz" not in client.get("/openapi.json").json()["paths"]


def test_persistent_services_and_backup_boundary():
    services = yaml.safe_load((ROOT / "compose.mysql.yaml").read_text("utf8"))["services"]
    assert not any("ports" in services[key] for key in ("mysql", "backend"))
    assert all(service.startswith("127.0.0.1:") for service in services["frontend"]["ports"])
    assert "reminders" in services["mysql"]["healthcheck"]["test"][1]
    for key in ("backend", "frontend"):
        assert "/healthz" in str(services[key]["healthcheck"]["test"])
    assert services["maintenance"]["profiles"] == ["maintenance"]
    assert "MYSQL_ROOT_PASSWORD" not in services["maintenance"]["environment"]
    assert "PyMySQL[rsa]" in (ROOT / "backend/requirements.txt").read_text("utf8")
