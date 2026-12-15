from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from app.agent import (
    _cleanup_temp_images,
    _run_codex_turn,
    _run_opencode_turn,
    _save_attached_images,
    stream_poe2_chat,
)
from app.main import MAX_ATTACHED_IMAGES, MAX_IMAGE_DATA_URL_CHARS, ChatRequest

SAMPLE_PNG_B64 = base64.b64encode(b"\x89PNG\r\n\x1a\nfake-png-bytes").decode("ascii")
SAMPLE_PNG_URL = f"data:image/png;base64,{SAMPLE_PNG_B64}"
SAMPLE_JPG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0fake-jpg-bytes").decode("ascii")
SAMPLE_JPG_URL = f"data:image/jpeg;base64,{SAMPLE_JPG_B64}"


def test_chat_request_accepts_valid_images() -> None:
    req = ChatRequest(
        messages=[{"role": "user", "content": "check this"}],
        images=[SAMPLE_PNG_URL, SAMPLE_JPG_URL],
    )
    assert req.images == [SAMPLE_PNG_URL, SAMPLE_JPG_URL]


def test_chat_request_rejects_too_many_images() -> None:
    with pytest.raises(ValidationError):
        ChatRequest(
            messages=[{"role": "user", "content": "too many"}],
            images=[SAMPLE_PNG_URL] * (MAX_ATTACHED_IMAGES + 1),
        )


def test_chat_request_rejects_invalid_image_url() -> None:
    for bad in [
        "https://example.com/a.png",
        "data:text/plain;base64,SGVsbG8=",
        "data:image/png,not-base64",
    ]:
        with pytest.raises(ValidationError):
            ChatRequest(
                messages=[{"role": "user", "content": "bad"}],
                images=[bad],
            )


def test_chat_request_rejects_oversized_image() -> None:
    huge = "data:image/png;base64," + ("A" * MAX_IMAGE_DATA_URL_CHARS)
    with pytest.raises(ValidationError):
        ChatRequest(
            messages=[{"role": "user", "content": "huge"}],
            images=[huge],
        )


def test_save_and_cleanup_attached_images(tmp_path: Path) -> None:
    upload_dir, paths = _save_attached_images([SAMPLE_PNG_URL, SAMPLE_JPG_URL], base_dir=tmp_path)
    assert upload_dir is not None
    assert upload_dir.exists()
    assert len(paths) == 2
    assert paths[0].endswith(".png")
    assert paths[1].endswith(".jpg")
    assert Path(paths[0]).read_bytes() == b"\x89PNG\r\n\x1a\nfake-png-bytes"

    _cleanup_temp_images(upload_dir)
    assert not upload_dir.exists()


def test_save_attached_images_does_not_leak_dir_on_invalid_input(tmp_path: Path) -> None:
    upload_dir, paths = _save_attached_images(["not-a-data-url", "data:image/png;base64,"], base_dir=tmp_path)
    assert upload_dir is None
    assert paths == []
    assert list(tmp_path.iterdir()) == []


def test_codex_and_opencode_pass_native_image_flags() -> None:
    async def _run() -> None:
        captured_cmds: list[tuple[str, ...]] = []

        async def _fake_exec(*cmd, **kwargs):
            captured_cmds.append(cmd)
            raise FileNotFoundError("stop before running subprocess")

        with patch("asyncio.create_subprocess_exec", side_effect=_fake_exec):
            async for _ in _run_codex_turn(
                "codex", "", "hi", 10, image_paths=["/tmp/shot1.png", "/tmp/shot2.jpg"]
            ):
                pass
            async for _ in _run_opencode_turn(
                "opencode", "", "hi", 10, image_paths=["/tmp/shot1.png"]
            ):
                pass

        assert captured_cmds[0][-5:] == ("-i", "/tmp/shot1.png", "-i", "/tmp/shot2.jpg", "-")
        assert captured_cmds[1][-2:] == ("-f", "/tmp/shot1.png")

    asyncio.run(_run())


def test_stream_poe2_chat_cleans_up_temp_images_on_abort(tmp_path: Path) -> None:
    created_dirs: list[Path] = []

    async def _fake_cli_turn(**kwargs):
        yield {"type": "token", "text": "partial"}
        yield {"type": "token", "text": " more"}

    async def _run() -> None:
        with (
            patch("app.agent.TMP_UPLOADS_DIR", tmp_path),
            patch("app.agent.shutil.which", return_value="/usr/bin/agy"),
            patch("app.agent._run_cli_turn", side_effect=_fake_cli_turn),
        ):
            gen = stream_poe2_chat(
                history=[{"role": "user", "content": "what is this item?"}],
                images=[SAMPLE_PNG_URL],
            )
            async for ev in gen:
                if ev.get("type") == "token":
                    created_dirs.extend(tmp_path.iterdir())
                    assert len(created_dirs) == 1
                    break
            await gen.aclose()

        assert len(created_dirs) == 1
        assert not created_dirs[0].exists()

    asyncio.run(_run())
