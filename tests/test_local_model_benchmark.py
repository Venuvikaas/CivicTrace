"""Offline asset integrity and false-success faults, without downloading models."""

from __future__ import annotations

import copy
import hashlib
import json
import socket
from pathlib import Path

import pytest

from scripts.local_model_benchmark import (
    MANIFEST,
    benchmark_environment,
    python_loopback_only,
    validate_observation,
    verify_snapshot,
)


@pytest.fixture
def snapshot(tmp_path):
    model = {"model": "example/model", "revision": "1" * 40, "files": []}
    folder = tmp_path / "models--example--model/snapshots" / model["revision"]
    folder.mkdir(parents=True)
    for name, data in [("config.json", b"{}"), ("chat_template.jinja", b"{{ messages }}")]:
        (folder / name).write_bytes(data)
        model["files"].append(
            {"file": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        )
    return tmp_path, folder, model


def test_verified_assets_include_the_pinned_reranker_template(snapshot):
    cache, folder, model = snapshot
    assert verify_snapshot(cache, model) == folder
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert "chat_template.jinja" in {i["file"] for i in manifest["models"]["reranker"]["files"]}
    (folder / "chat_template.jinja").unlink()
    with pytest.raises(FileNotFoundError):
        verify_snapshot(cache, model)


def test_changed_weights_or_config_cannot_load(snapshot):
    cache, folder, model = snapshot
    (folder / "config.json").write_bytes(b"[]")  # same size, different digest
    with pytest.raises(ValueError, match="hash/size"):
        verify_snapshot(cache, model)


def test_unrecorded_adapter_assets_cannot_change_the_runtime(snapshot):
    cache, folder, model = snapshot
    (folder / "adapter_config.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="unrecorded"):
        verify_snapshot(cache, model)


def test_manifest_paths_cannot_escape_the_snapshot(snapshot):
    cache, _, model = snapshot
    model["files"][0]["file"] = "../config.json"
    with pytest.raises(ValueError, match="unsafe"):
        verify_snapshot(cache, model)


def test_environment_keeps_system_settings_and_discards_ambient_models_and_tokens(monkeypatch):
    monkeypatch.setenv("SYSTEMROOT", "system-marker")
    monkeypatch.setenv("HF_TOKEN", "synthetic-secret")
    monkeypatch.setenv("DATABASE_URL", "production-marker")
    monkeypatch.setenv("REDIS_URL", "production-marker")
    monkeypatch.setenv("CIVICTRACE_EMBEDDING_MODEL", "ambient-model")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    env = benchmark_environment(Path("cache"), "baseline", manifest)
    assert env["SYSTEMROOT"] == "system-marker"
    assert env["DATABASE_URL"] == "sqlite://" and env["AUTH_MODE"] == "fake"
    assert "REDIS_URL" not in env and "production-marker" not in env.values()
    assert "HF_TOKEN" not in env and "CIVICTRACE_EMBEDDING_MODEL" not in env
    assert env["HF_HUB_OFFLINE"] == "1" and env["TRANSFORMERS_OFFLINE"] == "1"
    assert "synthetic-secret" not in env.values()


def test_python_network_guard_blocks_external_dns_and_connect_then_restores(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: ["local-stub"])
    resolver, connector = socket.getaddrinfo, socket.socket.connect
    with python_loopback_only() as blocked:
        assert socket.getaddrinfo("127.0.0.1", 80) == ["local-stub"]
        with pytest.raises(OSError, match="non-loopback"):
            socket.getaddrinfo("example.invalid", 443)
        with socket.socket() as client, pytest.raises(OSError, match="non-loopback"):
            client.connect(("192.0.2.1", 443))
    assert len(blocked) == 2
    assert socket.getaddrinfo is resolver and socket.socket.connect is connector


@pytest.fixture
def observation():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    summary = {"dataset": "canonical@v1", "split": "dev", "gates": {"passed": True}, "tasks": {}}
    for arm, kind in [("semantic", "embedding"), ("rerank", "reranker")]:
        model = manifest["models"][kind]
        summary["tasks"][arm] = {
            "model": {
                "available": True,
                "is_real_model": True,
                "model": model["model"],
                "model_revision": model["revision"],
            },
            "metrics": {"recall_at_5": {"n": 30, "value": 0.63}},
            "extras": {"rerank_status": "applied", "rerank_applied_queries": 30},
        }
    validate_observation(summary, "both", manifest)
    return summary, manifest


@pytest.mark.parametrize(
    "fault", ["unavailable", "wrong_pin", "empty", "fallback", "partial", "error"]
)
def test_passing_baseline_gates_cannot_hide_invalid_model_observations(observation, fault):
    original, manifest = observation
    summary = copy.deepcopy(original)
    arm = summary["tasks"]["rerank"]
    if fault == "unavailable":
        arm["model"]["available"] = False
    elif fault == "wrong_pin":
        arm["model"]["model_revision"] = "0" * 40
    elif fault == "empty":
        arm["metrics"]["recall_at_5"]["n"] = 0
    elif fault == "fallback":
        arm["extras"]["rerank_status"] = "rerank_unavailable"
    elif fault == "partial":
        arm["extras"]["rerank_applied_queries"] = 29
    else:
        arm["extras"]["route_errors"] = [{"code": "request_failed"}]
    with pytest.raises(ValueError):
        validate_observation(summary, "both", manifest)
