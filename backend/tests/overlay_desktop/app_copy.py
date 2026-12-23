"""A throwaway copy of the app with a made-up build. It runs until it is stopped, then deletes itself.

    ../../.venv/bin/python app_copy.py <new folder> [--port 8790] [--build <PoB2 file>]

It holds only files of the repository: no chats, settings or keys of the real app. It cannot ask an AI or look up prices.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
GAME_LOG = "2026/12/20 12:00:00 1 [INFO Client 1] : You have entered Clearfell.\n"


def copy_repository(folder: Path) -> None:
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "backend"],
                            cwd=REPO, capture_output=True, text=True, check=True).stdout
    for name in filter(None, listed.split("\0")):
        if (REPO / name).is_file() and not name.startswith("backend/tests/"):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / name, folder / name)
    (folder / "frontend").symlink_to(REPO / "frontend")
    (folder / "Client.txt").write_text(GAME_LOG)
    (folder / "no-ai").write_text("#!/bin/sh\nexit 1\n")
    (folder / "no-ai").chmod(0o755)


def import_build(port: int, build: Path) -> None:
    code = base64.urlsafe_b64encode(zlib.compress(build.read_bytes())).decode()
    request = urllib.request.Request(f"http://127.0.0.1:{port}/api/pob/import", json.dumps({"code_or_url": code}).encode(),
                                     {"content-type": "application/json"})
    urllib.request.urlopen(request, timeout=60).close()


def wait_for(server: subprocess.Popen, port: int) -> None:
    for _ in range(120):
        try:
            return urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5).close()
        except OSError:
            if server.poll() is not None:
                break
            time.sleep(0.25)
    sys.exit("The app did not start.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--build", type=Path, default=HERE / "build.xml")
    args = parser.parse_args()
    folder = args.folder.resolve()
    if folder.exists():
        sys.exit(f"{folder} exists already, and this folder is deleted at the end.")
    if not (REPO / "frontend" / "out").is_dir():
        sys.exit('The page is not built: run NEXT_PUBLIC_API_URL="" npm run build in frontend/')
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    server = None
    try:
        copy_repository(folder)
        env = {**os.environ, "AGY_BIN": str(folder / "no-ai"), "POE2_CLIENT_TXT": str(folder / "Client.txt"),
               "TRADE_PRICE_CHECK_ENABLED": "false", "DEBUG_TRACE_LOG": "false", "PYTHONDONTWRITEBYTECODE": "1"}
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(args.port)],
            cwd=folder / "backend", env=env)
        wait_for(server, args.port)
        import_build(args.port, args.build)
        print("ready", flush=True)
        server.wait()
    finally:
        if server and server.poll() is None:
            server.terminate()
            server.wait(15)
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
