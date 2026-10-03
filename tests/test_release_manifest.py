"""Release-manifest tests (Phase-12 remediation M5/L5).

Fail-closed provenance: generation must refuse a dirty checkout, never
bind a clean SHA to modified sources, reject unverifiable packages, and
record absent optional evidence as absent — never fabricated.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "gen_release_manifest.py"
_spec = importlib.util.spec_from_file_location("gen_release_manifest", _SCRIPT)
assert _spec and _spec.loader
manifest_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(manifest_mod)

GIT = shutil.which("git")
needs_git = pytest.mark.skipif(not GIT, reason="git binary not available")


def _run_main(monkeypatch, *argv):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(sys, "argv", ["gen_release_manifest.py", *argv])
    return manifest_mod.main()


def _git(*args, cwd):  # type: ignore[no-untyped-def]
    # Single subprocess site: GIT is the shutil.which-resolved test binary,
    # args are literals below — no test-controlled input reaches the shell.
    return subprocess.run([GIT, *args], cwd=cwd, check=True, capture_output=True)  # noqa: S603


@needs_git
def test_git_dirty_clean_repo(tmp_path):  # type: ignore[no-untyped-def]
    _git("init", cwd=tmp_path)
    _git("config", "user.email", "t@example.com", cwd=tmp_path)
    _git("config", "user.name", "t", cwd=tmp_path)
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    _git("add", ".", cwd=tmp_path)
    _git("commit", "-m", "x", cwd=tmp_path)
    assert manifest_mod._git_dirty(tmp_path) is False
    (tmp_path / "f.txt").write_text("y", encoding="utf-8")
    assert manifest_mod._git_dirty(tmp_path) is True


@needs_git
def test_git_dirty_untracked_and_missing_path(tmp_path):  # type: ignore[no-untyped-def]
    _git("init", cwd=tmp_path)
    (tmp_path / "new.txt").write_text("untracked", encoding="utf-8")
    assert manifest_mod._git_dirty(tmp_path) is True
    # Fail closed when git cannot tell (not a repo / no binary path).
    assert manifest_mod._git_dirty(tmp_path / "does-not-exist") is True


def test_main_refuses_dirty_tree_before_touching_package(monkeypatch, tmp_path, capsys):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(manifest_mod, "_git_dirty", lambda *a, **k: True)
    rc = _run_main(
        monkeypatch,
        "--package",
        str(tmp_path / "missing.zip"),
        "--out",
        str(tmp_path / "m.json"),
    )
    assert rc == 1
    assert "dirty" in capsys.readouterr().out
    assert not (tmp_path / "m.json").exists()


def test_main_proceeds_past_clean_tree_to_package_check(monkeypatch, tmp_path, capsys):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(manifest_mod, "_git_dirty", lambda *a, **k: False)
    rc = _run_main(
        monkeypatch,
        "--package",
        str(tmp_path / "missing.zip"),
        "--out",
        str(tmp_path / "m.json"),
    )
    assert rc == 2
    assert "package not found" in capsys.readouterr().out


def test_main_rejects_unverifiable_package(monkeypatch, tmp_path, capsys):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(manifest_mod, "_git_dirty", lambda *a, **k: False)
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a civic trace package")
    rc = _run_main(
        monkeypatch,
        "--package",
        str(bad),
        "--out",
        str(tmp_path / "m.json"),
        "--eval-reports",
        str(tmp_path / "no-reports"),
    )
    assert rc == 1
    assert "verification failed" in capsys.readouterr().out
    assert not (tmp_path / "m.json").exists()


def test_absent_optional_evidence_recorded_as_absent(monkeypatch, tmp_path):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(manifest_mod, "_git_dirty", lambda *a, **k: False)
    monkeypatch.setattr(
        manifest_mod, "verify_package_bytes", lambda _b: {"ok": True, "disclaimer": ""}
    )
    package = tmp_path / "pkg.zip"
    package.write_bytes(b"placeholder-bytes")
    out = tmp_path / "m.json"
    rc = _run_main(
        monkeypatch,
        "--package",
        str(package),
        "--out",
        str(out),
        "--eval-reports",
        str(tmp_path / "no-reports"),
    )
    assert rc == 0
    text = out.read_text(encoding="utf-8")
    body = json.loads(text)
    # Missing reports dir -> empty list, never fabricated entries.
    assert body["eval_reports"] == []
    assert body["git_tree_clean"] is True
    assert body["unsigned"] is True
    # Deterministic ordering: canonical re-serialization is byte-identical.
    assert text == json.dumps(body, indent=2, sort_keys=True) + "\n"
