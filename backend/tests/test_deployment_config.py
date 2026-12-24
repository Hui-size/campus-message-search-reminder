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
