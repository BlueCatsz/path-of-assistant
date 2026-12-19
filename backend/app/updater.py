"""In-app update check and safe updater (git pull --ff-only or GitHub release zipball)."""

from __future__ import annotations

import asyncio
import io
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import httpx

GITHUB_REPO = "ariftahab/path-of-assistant"
GITHUB_REPO_URL = f"https://github.com/{GITHUB_REPO}"
GITHUB_LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
ALLOWED_DOWNLOAD_HOSTS = frozenset({"api.github.com", "github.com", "codeload.github.com"})
PROJECT_ROOT = Path(__file__).resolve().parents[2]

CACHE_TTL_SECONDS = 60 * 60
MAX_ZIP_BYTES = 100 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 250 * 1024 * 1024

PROTECTED_EXACT = frozenset(
    {
        ".env",
        "backend/.env",
        "frontend/.env",
        "frontend/.env.local",
        "backend/data/sessions.db",
        "backend/data/item_translations.json",
        "backend/data/overlay_positions.json",
        "backend/data/overlay_settings.json",
        "backend/data/overlay_prefs.json",
    }
)
PROTECTED_PREFIXES = (
    ".git/",
    ".venv/",
    "venv/",
    "backend/.venv/",
    "backend/venv/",
    "frontend/node_modules/",
    "frontend/.next/",
    "backend/data/tmp_uploads/",
    "backend/data/pob_builds/",
)
PROTECTED_DATA_PREFIXES = (
    "sessions.db",
    "app_settings.json",
    "trade_price_state.",
    "trade_data_cache.json",
)

_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?$")
_update_lock = asyncio.Lock()
_status_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def parse_semver(version: str) -> tuple[int, int, int] | None:
    match = _SEMVER_RE.match(version.strip().lstrip("vV"))
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))


def is_newer_version(latest: str, current: str) -> bool:
    a = parse_semver(latest)
    b = parse_semver(current)
    if a is None or b is None:
        return latest.strip().lstrip("vV") != current.strip().lstrip("vV")
    return a > b


def is_protected_path(rel_posix: str) -> bool:
    """Return True for personal config, local DBs, venvs, and build caches never overwritten on update."""
    norm = rel_posix.replace("\\", "/").lstrip("/")
    lower = norm.lower()
    if lower in PROTECTED_EXACT:
        return True
    if any(lower.startswith(prefix) for prefix in PROTECTED_PREFIXES):
        return True
    if lower.startswith("backend/data/"):
        name = lower[len("backend/data/") :]
        if name.endswith(".log") or any(name.startswith(p) for p in PROTECTED_DATA_PREFIXES):
            return True
    return False


def _is_allowed_https_url(url: str) -> bool:
    parsed = urlsplit(url)
    return parsed.scheme == "https" and (parsed.hostname or "").lower() in ALLOWED_DOWNLOAD_HOSTS


def _install_mode(root: Path) -> str:
    return "git" if (root / ".git").exists() else "zip"


async def _fetch_latest_release(current_version: str) -> tuple[dict[str, str] | None, str | None]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"PathOfAssistant/{current_version}",
    }
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            res = await client.get(GITHUB_LATEST_RELEASE_API, headers=headers)
    except httpx.HTTPError:
        return None, "Could not reach GitHub."

    if res.status_code == 404:
        return None, "No releases found."
    if res.status_code == 403:
        return None, "GitHub rate limit reached."
    if res.status_code != 200:
        return None, "Could not reach GitHub."

    try:
        payload = res.json()
    except ValueError:
        return None, "Invalid release response."

    tag = str(payload.get("tag_name") or "").strip()
    if not tag:
        return None, "Invalid release response."

    html_url = str(payload.get("html_url") or "").strip()
    if not html_url.startswith("https://"):
        html_url = f"{GITHUB_REPO_URL}/releases"

    zipball_url = str(payload.get("zipball_url") or "").strip()
    if not zipball_url or not _is_allowed_https_url(zipball_url):
        zipball_url = ""

    return {
        "tag_name": tag,
        "version": tag.lstrip("vV"),
        "html_url": html_url,
        "zipball_url": zipball_url,
    }, None


async def check_update_status(
    current_version: str,
    force: bool = False,
    root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    now = time.monotonic()
    cached = _status_cache.get(current_version)
    if not force and cached and now - cached[0] < CACHE_TTL_SECONDS:
        return cached[1]

    mode = _install_mode(root)
    release, err = await _fetch_latest_release(current_version)
    if err or not release:
        return {
            "state": "error",
            "current": current_version,
            "latest": None,
            "release_url": f"{GITHUB_REPO_URL}/releases",
            "mode": mode,
            "message": err or "Could not check for updates.",
        }

    state = "update_available" if is_newer_version(release["version"], current_version) else "up_to_date"
    result = {
        "state": state,
        "current": current_version,
        "latest": release["version"],
        "release_url": release["html_url"],
        "mode": mode,
        "message": None,
    }
    _status_cache[current_version] = (now, result)
    return result


async def _download_zipball(url: str, current_version: str) -> bytes:
    """Download a GitHub release zipball while validating every redirect stays on allowed HTTPS hosts."""
    headers = {"User-Agent": f"PathOfAssistant/{current_version}"}
    current_url = url
    async with httpx.AsyncClient(timeout=120.0, follow_redirects=False) as client:
        for _ in range(6):
            if not _is_allowed_https_url(current_url):
                raise RuntimeError("Blocked unexpected download host.")
            async with client.stream("GET", current_url, headers=headers) as res:
                if res.status_code in (301, 302, 303, 307, 308):
                    location = res.headers.get("location")
                    if not location:
                        raise RuntimeError("Invalid redirect from GitHub.")
                    current_url = location
                    continue
                if res.status_code != 200:
                    raise RuntimeError(f"Download failed (HTTP {res.status_code}).")
                buf = io.BytesIO()
                total = 0
                async for chunk in res.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_ZIP_BYTES:
                        raise RuntimeError("Release archive exceeded size limit.")
                    buf.write(chunk)
                return buf.getvalue()
    raise RuntimeError("Too many redirects while downloading release.")


def _safe_extract_and_apply_zip(zip_bytes: bytes, root: Path) -> tuple[bool, bool]:
    """Validate and stage the zipball before copying non-protected files into ``root``."""
    with tempfile.TemporaryDirectory(prefix="poa_update_") as tmp:
        stage = Path(tmp).resolve()
        members: list[tuple[zipfile.ZipInfo, str]] = []
        total_uncompressed = 0

        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                # Reject symlinks embedded in release archives.
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise RuntimeError("Archive contains a symlink; update aborted.")
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                    raise RuntimeError("Extracted archive exceeded size limit.")

                raw_path = info.filename.replace("\\", "/")
                parts = PurePosixPath(raw_path).parts
                if len(parts) < 2 or raw_path.startswith("/") or ":" in raw_path or ".." in parts:
                    raise RuntimeError("Archive contains an unsafe file path.")
                rel = "/".join(parts[1:])  # Strip GitHub's single top-level repo-<sha>/ folder.
                if not rel:
                    continue
                members.append((info, rel))

            prefixes = {PurePosixPath(info.filename.replace("\\", "/")).parts[0] for info, _ in members}
            if len(prefixes) != 1:
                raise RuntimeError("Unexpected release archive layout.")

            for info, rel in members:
                if is_protected_path(rel):
                    continue
                dest = (stage / rel).resolve()
                if not dest.is_relative_to(stage):
                    raise RuntimeError("Archive path escaped staging directory.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, dest.open("wb") as out:
                    shutil.copyfileobj(src, out)

        if not (stage / "backend" / "app" / "main.py").is_file() or not (
            stage / "frontend" / "package.json"
        ).is_file():
            raise RuntimeError("Downloaded archive does not look like Path of Assistant.")

        req_rel = "backend/requirements.txt"
        old_req = (root / req_rel).read_bytes().replace(b"\r\n", b"\n") if (root / req_rel).is_file() else b""
        new_req = (stage / req_rel).read_bytes().replace(b"\r\n", b"\n") if (stage / req_rel).is_file() else b""
        req_changed = new_req != old_req
        frontend_changed = False

        for staged_file in stage.rglob("*"):
            if not staged_file.is_file():
                continue
            rel = staged_file.relative_to(stage).as_posix()
            if is_protected_path(rel):
                continue
            target = (root / rel).resolve()
            if not target.is_relative_to(root.resolve()):
                continue
            if rel.startswith("frontend/") and not frontend_changed:
                if not target.is_file() or target.read_bytes() != staged_file.read_bytes():
                    frontend_changed = True
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp_target = target.with_name(target.name + ".poa_tmp")
            shutil.copy2(staged_file, tmp_target)
            os.replace(tmp_target, target)

        return req_changed, frontend_changed


def _run_cmd(cmd: list[str], cwd: Path, env: dict[str, str] | None = None, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _post_update_steps(root: Path, req_changed: bool, frontend_changed: bool) -> list[str]:
    warnings: list[str] = []
    if req_changed:
        req_file = root / "backend" / "requirements.txt"
        if req_file.is_file():
            try:
                res = _run_cmd([sys.executable, "-m", "pip", "install", "-r", str(req_file)], root / "backend")
                if res.returncode != 0:
                    warnings.append("Python dependencies failed to update; run pip install -r requirements.txt manually.")
            except (OSError, subprocess.SubprocessError):
                warnings.append("Could not run pip install; update Python dependencies manually.")

    if frontend_changed:
        frontend_dir = root / "frontend"
        npm_bin = shutil.which("npm")
        if not npm_bin:
            warnings.append("npm not found; frontend/out was not rebuilt.")
        elif not (frontend_dir / "node_modules").is_dir():
            warnings.append("frontend/node_modules missing; run npm install && npm run build in frontend/.")
        else:
            env = {**os.environ, "NEXT_PUBLIC_API_URL": ""}
            try:
                res = _run_cmd([npm_bin, "run", "build"], frontend_dir, env=env)
                if res.returncode != 0:
                    warnings.append("Frontend rebuild failed; run npm run build inside frontend/ manually.")
            except (OSError, subprocess.SubprocessError):
                warnings.append("Could not rebuild frontend; run npm run build inside frontend/ manually.")

    return warnings


def _apply_git_update(root: Path) -> tuple[bool, str, list[str]]:
    git_bin = shutil.which("git")
    if not git_bin:
        return False, "git is not installed on PATH.", []

    status = _run_cmd([git_bin, "status", "--porcelain"], root, timeout=30)
    if status.returncode != 0:
        return False, "Could not inspect git status.", []
    if status.stdout.strip():
        return (
            False,
            "Local git changes detected. Commit or stash them before updating, or download from GitHub.",
            [],
        )

    req_file = root / "backend" / "requirements.txt"
    old_req = req_file.read_bytes() if req_file.is_file() else b""

    pull = _run_cmd([git_bin, "pull", "--ff-only"], root, timeout=120)
    if pull.returncode != 0:
        detail = (pull.stderr or pull.stdout or "").strip().splitlines()
        reason = detail[-1] if detail else "git pull --ff-only failed."
        return False, reason, []

    new_req = req_file.read_bytes() if req_file.is_file() else b""
    warnings = _post_update_steps(root, req_changed=(new_req != old_req), frontend_changed=True)
    return True, "", warnings


async def apply_update(current_version: str, root: Path = PROJECT_ROOT) -> dict[str, Any]:
    if _update_lock.locked():
        return {
            "status": "busy",
            "method": _install_mode(root),
            "previous_version": current_version,
            "version": current_version,
            "restart_required": False,
            "warnings": [],
            "release_url": f"{GITHUB_REPO_URL}/releases",
            "message": "An update is already running.",
        }

    async with _update_lock:
        mode = _install_mode(root)
        release, err = await _fetch_latest_release(current_version)
        if err or not release:
            return {
                "status": "failed",
                "method": mode,
                "previous_version": current_version,
                "version": current_version,
                "restart_required": False,
                "warnings": [],
                "release_url": f"{GITHUB_REPO_URL}/releases",
                "message": err or "Could not check GitHub for updates.",
            }

        latest = release["version"]
        release_url = release["html_url"]
        if not is_newer_version(latest, current_version):
            return {
                "status": "up_to_date",
                "method": mode,
                "previous_version": current_version,
                "version": current_version,
                "restart_required": False,
                "warnings": [],
                "release_url": release_url,
                "message": "Already up to date.",
            }

        try:
            if mode == "git":
                ok, reason, warnings = await asyncio.to_thread(_apply_git_update, root)
                if not ok:
                    return {
                        "status": "failed",
                        "method": "git",
                        "previous_version": current_version,
                        "version": current_version,
                        "restart_required": False,
                        "warnings": [],
                        "release_url": release_url,
                        "message": reason,
                    }
            else:
                if not release["zipball_url"]:
                    return {
                        "status": "failed",
                        "method": "zip",
                        "previous_version": current_version,
                        "version": current_version,
                        "restart_required": False,
                        "warnings": [],
                        "release_url": release_url,
                        "message": "Release archive URL missing; download manually from GitHub.",
                    }
                zip_bytes = await _download_zipball(release["zipball_url"], current_version)
                req_changed, frontend_changed = await asyncio.to_thread(
                    _safe_extract_and_apply_zip, zip_bytes, root
                )
                warnings = await asyncio.to_thread(
                    _post_update_steps, root, req_changed, frontend_changed
                )
        except Exception as exc:
            return {
                "status": "failed",
                "method": mode,
                "previous_version": current_version,
                "version": current_version,
                "restart_required": False,
                "warnings": [],
                "release_url": release_url,
                "message": str(exc) or "Update failed.",
            }

        _status_cache.clear()
        return {
            "status": "updated",
            "method": mode,
            "previous_version": current_version,
            "version": latest,
            "restart_required": True,
            "warnings": warnings,
            "release_url": release_url,
            "message": f"Updated to v{latest}. Restart Path of Assistant to apply.",
        }
