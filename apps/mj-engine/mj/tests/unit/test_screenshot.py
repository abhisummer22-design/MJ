"""system.screenshot: the PNG it writes, where it puts it, and how the result is checked.

The real screen is not used for pixel checks, because it is black whenever the PC is locked or its display is
off. The pixel path (channel order, row order) is instead proved on an offscreen bitmap of known colours.
"""

import asyncio
import ctypes
import struct
import sys
import zlib
from ctypes import wintypes
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mj.core.config import Settings
from mj.domain.enums import VerificationStatus
from mj.domain.tool import ToolCall, ToolResult
from mj.execution import ExecutionContext
from mj.execution.errors import ToolExecutionFailedError
from mj.tools.system.capture.models import ScreenshotArgs
from mj.tools.system.capture.png import encode_png, read_png_size
from mj.tools.system.capture.service import (
    ScreenshotError,
    ScreenshotService,
    default_screenshot_folder,
    is_flat,
    load_gdi,
    read_bgra,
)
from mj.tools.system.screenshot import ScreenshotTool
from mj.verification.observer import SystemObserver
from mj.verification.registry import get_default_verification_registry
from mj.verification.strategies import ScreenshotVerificationStrategy

CONTEXT = ExecutionContext(request_id="r", session_id="s")
NOON = datetime(2026, 9, 19, 12, 0, 0, tzinfo=UTC)


def bgra(width: int, height: int, pixel: tuple[int, int, int]) -> bytes:
    """A picture of one colour, given as (r, g, b)."""
    r, g, b = pixel
    return bytes([b, g, r, 255]) * (width * height)


def frame(width: int = 6, height: int = 4) -> bytes:
    """Left half red, right half blue, top row green: not flat, and the corners are distinguishable."""
    rows = []
    for y in range(height):
        row = b""
        for x in range(width):
            r, g, b = (0, 255, 0) if y == 0 else ((255, 0, 0) if x < width // 2 else (0, 0, 255))
            row += bytes([b, g, r, 255])
        rows.append(row)
    return b"".join(rows)


def decode(png: bytes) -> tuple[int, int, list[list[tuple[int, int, int]]]]:
    """A tiny independent PNG reader for the images this encoder writes (8-bit RGB, filter 0)."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    pos, chunks = 8, {}
    while pos < len(png):
        length, kind = struct.unpack(">I4s", png[pos : pos + 8])
        data = png[pos + 8 : pos + 8 + length]
        (crc,) = struct.unpack(">I", png[pos + 8 + length : pos + 12 + length])
        assert crc == zlib.crc32(kind + data) & 0xFFFFFFFF, f"bad CRC on {kind!r}"
        chunks.setdefault(kind, b"")
        chunks[kind] += data
        pos += 12 + length
    width, height, depth, colour, *_ = struct.unpack(">IIBBBBB", chunks[b"IHDR"])
    assert (depth, colour) == (8, 2)
    raw = zlib.decompress(chunks[b"IDAT"])
    stride = width * 3 + 1
    rows = []
    for y in range(height):
        line = raw[y * stride : (y + 1) * stride]
        assert line[0] == 0
        rows.append([tuple(line[1 + x * 3 : 4 + x * 3]) for x in range(width)])
    return width, height, rows


# ==========================================
# The PNG encoder
# ==========================================


def test_the_encoder_writes_a_png_that_reads_back_pixel_for_pixel():
    png = encode_png(6, 4, frame())

    width, height, rows = decode(png)

    assert (width, height) == (6, 4)
    assert rows[0] == [(0, 255, 0)] * 6  # top row green: rows are the right way up
    assert rows[1][0] == (255, 0, 0) and rows[1][5] == (0, 0, 255)  # red left, blue right: r and b are the right way round


def test_the_size_of_a_png_can_be_read_without_decoding_it():
    assert read_png_size(encode_png(6, 4, frame())) == (6, 4)
    assert read_png_size(b"not a png at all, just some text bytes") is None
    assert read_png_size(b"") is None


@pytest.mark.parametrize(("width", "height", "size"), [(0, 4, 0), (4, 0, 0), (2, 2, 15), (2, 2, 17)])
def test_the_encoder_refuses_pixels_that_do_not_fit_the_size(width: int, height: int, size: int):
    with pytest.raises(ValueError):
        encode_png(width, height, bytes(size))


def test_a_large_picture_is_encoded_quickly_enough_for_a_4k_screen():
    import time

    pixels = bgra(3840, 2160, (30, 60, 90))
    started = time.perf_counter()
    png = encode_png(3840, 2160, pixels)

    assert time.perf_counter() - started < 8
    assert read_png_size(png) == (3840, 2160)


def test_a_flat_picture_is_recognised_and_a_real_one_is_not():
    assert is_flat(bgra(50, 40, (0, 0, 0)))
    assert is_flat(bgra(50, 40, (255, 255, 255)))
    assert not is_flat(frame(50, 40))
    single_different = bytearray(bgra(50, 40, (0, 0, 0)))
    single_different[-4:] = bytes([1, 2, 3, 255])  # the last pixel differs
    assert not is_flat(bytes(single_different))


# ==========================================
# The pixel path, on an offscreen bitmap
# ==========================================


@pytest.mark.skipif(sys.platform != "win32", reason="GDI is Windows only")
def test_pixels_read_from_a_gdi_bitmap_have_the_right_channels_and_row_order():
    user32, gdi32 = load_gdi()
    handle = ctypes.c_void_p
    user32.FillRect.argtypes, user32.FillRect.restype = [handle, ctypes.POINTER(wintypes.RECT), handle], ctypes.c_int
    gdi32.CreateSolidBrush.argtypes, gdi32.CreateSolidBrush.restype = [wintypes.DWORD], handle
    width, height = 8, 4

    screen_dc = user32.GetDC(None)  # only to make a compatible bitmap: nothing is read from the screen
    memory_dc = gdi32.CreateCompatibleDC(screen_dc)
    bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
    original = gdi32.SelectObject(memory_dc, bitmap)
    try:

        def paint(left: int, top: int, right: int, bottom: int, rgb: tuple[int, int, int]) -> None:
            brush = gdi32.CreateSolidBrush(rgb[0] | (rgb[1] << 8) | (rgb[2] << 16))  # COLORREF is 0x00BBGGRR
            user32.FillRect(memory_dc, ctypes.byref(wintypes.RECT(left, top, right, bottom)), brush)
            gdi32.DeleteObject(brush)

        paint(0, 0, width, height, (10, 20, 30))
        paint(0, 0, 2, 1, (255, 0, 0))
        paint(width - 2, height - 1, width, height, (0, 0, 255))
        pixels = read_bgra(gdi32, memory_dc, bitmap, width, height)
    finally:
        gdi32.SelectObject(memory_dc, original)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(None, screen_dc)

    rows = decode(encode_png(width, height, pixels))[2]
    assert rows[0][0] == (255, 0, 0)  # top-left is red
    assert rows[height - 1][width - 1] == (0, 0, 255)  # bottom-right is blue
    assert rows[height - 1][0] == (10, 20, 30)  # and the rest is the background


# ==========================================
# The service
# ==========================================


def service(tmp_path: Path, pixels: bytes | None = None, size: tuple[int, int] = (6, 4), clock: datetime = NOON) -> ScreenshotService:
    data = pixels if pixels is not None else frame(*size)
    return ScreenshotService(capturer=lambda: (*size, data), folder=lambda: tmp_path, clock=lambda: clock)


@pytest.mark.asyncio
async def test_a_screenshot_is_saved_as_a_png_and_only_its_details_are_returned(tmp_path: Path):
    result = await service(tmp_path).take()

    path = Path(result.path)
    assert path.parent == tmp_path and path.name == "MJ-screenshot-2026-09-19_12-00-00.png"
    assert (result.width, result.height, result.blank) == (6, 4, False)
    assert result.size_bytes == path.stat().st_size
    assert decode(path.read_bytes())[:2] == (6, 4)
    assert not hasattr(result, "pixels") and "\x89PNG" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_two_screenshots_in_the_same_second_do_not_overwrite_each_other(tmp_path: Path):
    shots = service(tmp_path)

    first, second, third = await shots.take(), await shots.take(), await shots.take()

    assert len({first.path, second.path, third.path}) == 3
    assert Path(second.path).name.endswith("-2.png") and Path(third.path).name.endswith("-3.png")
    assert len(list(tmp_path.glob("*.png"))) == 3


@pytest.mark.asyncio
async def test_the_folder_is_created_if_it_does_not_exist_yet(tmp_path: Path):
    target = tmp_path / "Pictures" / "Screenshots"
    result = await ScreenshotService(capturer=lambda: (6, 4, frame()), folder=lambda: target).take()

    assert Path(result.path).parent == target and target.is_dir()


@pytest.mark.asyncio
async def test_a_blank_screen_is_saved_but_the_user_is_warned(tmp_path: Path):
    result = await service(tmp_path, pixels=bgra(6, 4, (0, 0, 0))).take()

    assert result.blank is True
    assert "locked" in result.message and Path(result.path).exists()


@pytest.mark.asyncio
async def test_the_delay_is_waited_before_capturing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    order: list[str] = []
    real_sleep = asyncio.sleep

    async def fake_sleep(seconds: float) -> None:
        order.append(f"wait {seconds}")
        await real_sleep(0)

    def capture() -> tuple[int, int, bytes]:
        order.append("capture")
        return 6, 4, frame()

    monkeypatch.setattr("mj.tools.system.capture.service.asyncio.sleep", fake_sleep)

    await ScreenshotService(capturer=capture, folder=lambda: tmp_path, clock=lambda: NOON).take(delay_seconds=3)

    assert order == ["wait 3", "capture"]


@pytest.mark.asyncio
async def test_a_dry_run_captures_and_writes_nothing(tmp_path: Path):
    def capture() -> tuple[int, int, bytes]:
        raise AssertionError("must not capture")

    result = await ScreenshotService(capturer=capture, folder=lambda: tmp_path).take(dry_run=True)

    assert result.status == "DRY_RUN" and list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_a_capture_that_fails_is_reported(tmp_path: Path):
    def capture() -> tuple[int, int, bytes]:
        raise ScreenshotError("Windows would not copy the screen.")

    with pytest.raises(ScreenshotError, match="would not copy"):
        await ScreenshotService(capturer=capture, folder=lambda: tmp_path).take()


@pytest.mark.asyncio
async def test_a_folder_that_cannot_be_written_is_reported(tmp_path: Path):
    blocker = tmp_path / "a-file-where-the-folder-should-be"
    blocker.write_text("x")

    with pytest.raises(ScreenshotError, match="Could not save"):
        await ScreenshotService(capturer=lambda: (6, 4, frame()), folder=lambda: blocker / "sub").take()


def test_the_folder_defaults_to_pictures_screenshots_and_can_be_set(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr("mj.tools.system.capture.service.get_settings", lambda: Settings(_env_file=None, APP_ENV="test"))
    assert default_screenshot_folder() == Path.home() / "Pictures" / "Screenshots"

    monkeypatch.setattr(
        "mj.tools.system.capture.service.get_settings", lambda: Settings(_env_file=None, APP_ENV="test", SCREENSHOT_DIR=str(tmp_path))
    )
    assert default_screenshot_folder() == tmp_path


# ==========================================
# The tool
# ==========================================


def test_the_delay_is_bounded():
    assert ScreenshotArgs().delay_seconds == 0
    with pytest.raises(ValueError):
        ScreenshotArgs(delay_seconds=11)
    with pytest.raises(ValueError):
        ScreenshotArgs(delay_seconds=-1)


@pytest.mark.asyncio
async def test_the_tool_saves_a_screenshot_and_reports_its_path(tmp_path: Path):
    result = await ScreenshotTool(service(tmp_path)).execute(CONTEXT, {"delay_seconds": 0})

    assert Path(result["path"]).is_file() and result["width"] == 6 and result["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_a_failure_becomes_a_tool_failure_with_the_reason(tmp_path: Path):
    def capture() -> tuple[int, int, bytes]:
        raise ScreenshotError("Windows reported no screen to capture.")

    tool = ScreenshotTool(ScreenshotService(capturer=capture, folder=lambda: tmp_path))

    with pytest.raises(ToolExecutionFailedError, match="no screen"):
        await tool.execute(CONTEXT, {})


# ==========================================
# Verification
# ==========================================


def call() -> ToolCall:
    return ToolCall(call_id="c", tool_name="system.screenshot", arguments={}, task_id="t", step_id="s")


def outcome(data: dict | None, success: bool = True) -> ToolResult:
    return ToolResult(call_id="c", tool_name="system.screenshot", success=success, data=data)


async def verify(result: ToolResult):
    return await ScreenshotVerificationStrategy().verify(call(), result, SystemObserver())


@pytest.mark.asyncio
async def test_a_real_screenshot_file_is_verified(tmp_path: Path):
    reported = (await service(tmp_path).take()).model_dump()

    verdict = await verify(outcome(reported))

    assert verdict.status == VerificationStatus.VERIFIED


@pytest.mark.asyncio
async def test_a_screenshot_that_is_not_on_disk_fails_verification(tmp_path: Path):
    reported = (await service(tmp_path).take()).model_dump()
    Path(reported["path"]).unlink()

    verdict = await verify(outcome(reported))

    assert verdict.status == VerificationStatus.FAILED
    assert "missing" in (verdict.error or "")  # said as a missing file, not as a broken picture


@pytest.mark.asyncio
async def test_a_file_that_is_not_the_reported_picture_fails_verification(tmp_path: Path):
    reported = (await service(tmp_path).take()).model_dump()
    Path(reported["path"]).write_bytes(b"this is not a png but it is not empty either")

    assert (await verify(outcome(reported))).status == VerificationStatus.FAILED
    Path(reported["path"]).write_bytes(encode_png(3, 3, frame(3, 3)))  # a real PNG, but of another size
    assert (await verify(outcome(reported))).status == VerificationStatus.FAILED


@pytest.mark.asyncio
async def test_a_failed_tool_result_and_a_dry_run_are_handled(tmp_path: Path):
    assert (await verify(outcome(None, success=False))).status == VerificationStatus.FAILED
    dry = (await ScreenshotService(folder=lambda: tmp_path).take(dry_run=True)).model_dump()
    assert (await verify(outcome(dry))).status == VerificationStatus.NOT_REQUIRED


def test_the_default_registry_verifies_screenshots_with_this_strategy():
    assert get_default_verification_registry().get_strategy_for_tool("system.screenshot").name == "SCREENSHOT_VERIFICATION"
