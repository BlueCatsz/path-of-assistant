"""Tests for the update checker and safe updater."""

import io
import stat
import subprocess
import zipfile

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app import updater


def _build_zip(files: dict[str, bytes], top: str = "ariftahab-path-of-assistant-abc123") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for rel, content in files.items():
            zf.writestr(f"{top}/{rel}", content)
    return buf.getvalue()


def test_is_newer_version():
    assert updater.is_newer_version("1.5.2", "1.5.1") is True
    assert updater.is_newer_version("v1.10.0", "1.9.9") is True
    assert updater.is_newer_version("v2.0", "1.9.9") is True
    assert updater.is_newer_version("v1.5.1", "1.5.1") is False
    assert updater.is_newer_version("1.5.0", "1.5.1") is False


def test_is_protected_path():
    assert updater.is_protected_path(".env") is True
    assert updater.is_protected_path("backend/.env") is True
    assert updater.is_protected_path("backend/data/sessions.db") is True
    assert updater.is_protected_path("backend/data/sessions.db-wal") is True
    assert updater.is_protected_path("backend/data/app_settings.json") is True
    assert updater.is_protected_path("backend/data/pob_builds/hero.xml") is True
    assert updater.is_protected_path("backend/data/debug.log") is True
    assert updater.is_protected_path("backend/.venv/Scripts/python.exe") is True
    assert updater.is_protected_path("frontend/node_modules/next/package.json") is True
    assert updater.is_protected_path("backend/app/main.py") is False
    assert updater.is_protected_path("frontend/src/app/page.tsx") is False


def test_allowed_https_url():
    assert updater._is_allowed_https_url("https://api.github.com/repos/a/b/zipball/v1.5.2") is True
    assert updater._is_allowed_https_url("https://codeload.github.com/a/b/legacy.zip/refs/tags/v1.5.2") is True
    assert updater._is_allowed_https_url("http://github.com/a/b.zip") is False
    assert updater._is_allowed_https_url("https://evil.example/payload.zip") is False


def test_safe_extract_and_apply_zip_preserves_protected_files(tmp_path):
    (tmp_path / "backend" / "data").mkdir(parents=True)
    (tmp_path / "backend" / ".env").write_text("SECRET=keep\n", encoding="utf-8")
    (tmp_path / "backend" / "data" / "sessions.db").write_bytes(b"db-keep")
    (tmp_path / "backend" / "requirements.txt").write_text("fastapi>=0.115.0\n", encoding="utf-8")

    payload = _build_zip(
        {
            "backend/app/main.py": b"# updated\n",
            "backend/requirements.txt": b"fastapi>=0.115.0\n",
            "backend/.env": b"SECRET=overwrite\n",
            "backend/data/sessions.db": b"db-wiped",
            "frontend/package.json": b'{"name": "fe"}',
        }
    )

    req_changed, fe_changed = updater._safe_extract_and_apply_zip(payload, tmp_path)
    assert req_changed is False
    assert fe_changed is True
    assert (tmp_path / "backend" / "app" / "main.py").read_bytes() == b"# updated\n"
    assert (tmp_path / "backend" / ".env").read_text(encoding="utf-8") == "SECRET=keep\n"
    assert (tmp_path / "backend" / "data" / "sessions.db").read_bytes() == b"db-keep"


def test_safe_extract_rejects_traversal_and_symlinks(tmp_path):
    bad_traversal = _build_zip(
        {
            "backend/app/main.py": b"ok",
            "../escape.txt": b"bad",
        }
    )
    with pytest.raises(RuntimeError, match="unsafe file path"):
        updater._safe_extract_and_apply_zip(bad_traversal, tmp_path)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("repo-123/backend/app/link.py")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(RuntimeError, match="symlink"):
        updater._safe_extract_and_apply_zip(buf.getvalue(), tmp_path)


def test_apply_update_refuses_dirty_git_repo(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(updater.shutil, "which", lambda _name: "git")
    monkeypatch.setattr(
        updater,
        "_run_cmd",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(["git"], 0, stdout=" M README.md\n", stderr=""),
    )

    ok, reason, warnings = updater._apply_git_update(tmp_path)
    assert ok is False
    assert "Local git changes" in reason
    assert warnings == []


def test_update_route_blocks_cross_origin():
    client = TestClient(main_mod.app)
    res = client.post("/api/update", headers={"Origin": "https://evil.example"})
    assert res.status_code == 403


@pytest.mark.anyio
async def test_apply_update_zip_end_to_end(tmp_path, monkeypatch):
    updater._status_cache.clear()
    payload = _build_zip(
        {
            "backend/app/main.py": b'version="1.5.2"\n',
            "backend/requirements.txt": b"fastapi>=0.115.0\n",
            "frontend/package.json": b'{"name": "fe"}',
        }
    )

    async def fake_fetch(_current):
        return (
            {
                "tag_name": "v1.5.2",
                "version": "1.5.2",
                "html_url": "https://github.com/ariftahab/path-of-assistant/releases/tag/v1.5.2",
                "zipball_url": "https://api.github.com/repos/ariftahab/path-of-assistant/zipball/v1.5.2",
            },
            None,
        )

    async def fake_download(_url, _current):
        return payload

    monkeypatch.setattr(updater, "_fetch_latest_release", fake_fetch)
    monkeypatch.setattr(updater, "_download_zipball", fake_download)
    monkeypatch.setattr(updater, "_post_update_steps", lambda *_args: [])

    result = await updater.apply_update("1.5.1", root=tmp_path)
    assert result["status"] == "updated"
    assert result["method"] == "zip"
    assert result["version"] == "1.5.2"
    assert result["restart_required"] is True
    assert (tmp_path / "backend" / "app" / "main.py").read_bytes() == b'version="1.5.2"\n'
