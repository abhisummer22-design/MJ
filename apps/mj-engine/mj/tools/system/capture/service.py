"""Taking a screenshot of the whole desktop and saving it as a PNG.

The picture is saved on this PC and only its path and size are returned: the image itself never goes to the
AI model. It covers every monitor (the "virtual screen"), at the monitors' real resolution.
"""

from __future__ import annotations

import asyncio
import ctypes
import functools
import sys
from collections.abc import Callable
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Any

from mj.core.config import get_settings
from mj.tools.system.capture.models import ScreenshotResultData
from mj.tools.system.capture.png import encode_png


class ScreenshotError(Exception):
    """The screen could not be captured or saved. The message says why, in words fit to show the user."""


ScreenCapturer = Callable[[], tuple[int, int, bytes]]
"""Grabs the desktop as (width, height, top-down BGRA pixels)."""

_SM_XVIRTUALSCREEN, _SM_YVIRTUALSCREEN, _SM_CXVIRTUALSCREEN, _SM_CYVIRTUALSCREEN = 76, 77, 78, 79
_SRCCOPY = 0x00CC0020
_CAPTUREBLT = 0x40000000  # include layered windows, e.g. transparent overlays
_DIB_RGB_COLORS = 0
_PER_MONITOR_AWARE_V2 = -4


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("bmiHeader", _BitmapInfoHeader), ("bmiColors", wintypes.DWORD * 3)]


@functools.cache
def load_gdi() -> tuple[Any, Any]:
    """user32 and gdi32 with the signatures this module needs, so 64-bit handles are never cut to 32 bits."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    handle = ctypes.c_void_p
    int_ = ctypes.c_int
    user32.GetDC.argtypes, user32.GetDC.restype = [handle], handle
    user32.ReleaseDC.argtypes = [handle, handle]
    user32.GetSystemMetrics.argtypes, user32.GetSystemMetrics.restype = [int_], int_
    gdi32.CreateCompatibleDC.argtypes, gdi32.CreateCompatibleDC.restype = [handle], handle
    gdi32.CreateCompatibleBitmap.argtypes, gdi32.CreateCompatibleBitmap.restype = [handle, int_, int_], handle
    gdi32.SelectObject.argtypes, gdi32.SelectObject.restype = [handle, handle], handle
    gdi32.BitBlt.argtypes = [handle, int_, int_, int_, int_, handle, int_, int_, wintypes.DWORD]
    gdi32.BitBlt.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [handle, handle, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.GetDIBits.restype = int_
    gdi32.DeleteObject.argtypes = [handle]
    gdi32.DeleteDC.argtypes = [handle]
    return user32, gdi32


def read_bgra(gdi32: Any, memory_dc: Any, bitmap: Any, width: int, height: int) -> bytes:
    """The pixels of `bitmap` (selected into `memory_dc`) as top-down BGRA."""
    info = _BitmapInfo()
    info.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
    info.bmiHeader.biWidth = width
    info.bmiHeader.biHeight = -height  # negative: rows run top to bottom
    info.bmiHeader.biPlanes = 1
    info.bmiHeader.biBitCount = 32
    pixels = ctypes.create_string_buffer(width * height * 4)
    if gdi32.GetDIBits(memory_dc, bitmap, 0, height, pixels, ctypes.byref(info), _DIB_RGB_COLORS) != height:
        raise ScreenshotError("Windows would not hand over the screen's pixels.")
    return pixels.raw


def capture_virtual_screen() -> tuple[int, int, bytes]:
    """The whole desktop, all monitors, through GDI. Windows only."""
    if sys.platform != "win32":
        raise ScreenshotError("Screenshots are only available on Windows.")
    user32, gdi32 = load_gdi()

    # Without this, a display scaled to 150% is captured at the smaller "logical" size and comes out soft.
    previous_awareness = None
    try:
        user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        previous_awareness = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(_PER_MONITOR_AWARE_V2))
    except (AttributeError, OSError):
        pass  # an older Windows: the capture is simply at logical size

    screen_dc = memory_dc = bitmap = original = None
    try:
        left, top = user32.GetSystemMetrics(_SM_XVIRTUALSCREEN), user32.GetSystemMetrics(_SM_YVIRTUALSCREEN)
        width, height = user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN), user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN)
        if width <= 0 or height <= 0:
            raise ScreenshotError("Windows reported no screen to capture.")

        screen_dc = user32.GetDC(None)
        memory_dc = gdi32.CreateCompatibleDC(screen_dc)
        bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
        if not (screen_dc and memory_dc and bitmap):
            raise ScreenshotError("Windows would not set up the drawing surface for a screenshot.")
        original = gdi32.SelectObject(memory_dc, bitmap)
        if not gdi32.BitBlt(memory_dc, 0, 0, width, height, screen_dc, left, top, _SRCCOPY | _CAPTUREBLT):
            raise ScreenshotError("Windows would not copy the screen. It may be locked or on a secure screen.")
        return width, height, read_bgra(gdi32, memory_dc, bitmap, width, height)
    finally:
        if memory_dc and original:
            gdi32.SelectObject(memory_dc, original)  # a bitmap still selected into a DC cannot be deleted
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if memory_dc:
            gdi32.DeleteDC(memory_dc)
        if screen_dc:
            user32.ReleaseDC(None, screen_dc)
        if previous_awareness:
            user32.SetThreadDpiAwarenessContext(previous_awareness)


def is_flat(bgra: bytes) -> bool:
    """Whether the picture is one single colour, sampled every 251st pixel (a prime, so no row pattern lines up)."""
    first = bgra[:4]
    return all(bgra[i : i + 4] == first for i in range(0, len(bgra), 4 * 251)) and bgra[-4:] == first


def default_screenshot_folder() -> Path:
    """The folder screenshots go to: the SCREENSHOT_DIR setting, or Pictures\\Screenshots (where Windows keeps its own)."""
    configured = get_settings().SCREENSHOT_DIR
    if configured and configured.strip():
        return Path(configured.strip()).expanduser()
    return Path.home() / "Pictures" / "Screenshots"


class ScreenshotService:
    """Captures the desktop and writes the PNG."""

    def __init__(
        self,
        capturer: ScreenCapturer = capture_virtual_screen,
        folder: Callable[[], Path] = default_screenshot_folder,
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._capturer = capturer
        self._folder = folder
        self._clock = clock

    async def take(self, delay_seconds: int = 0, *, dry_run: bool = False) -> ScreenshotResultData:
        folder = self._folder()
        if dry_run:
            return ScreenshotResultData(
                path=str(folder / "MJ-screenshot.png"),
                folder=str(folder),
                width=0,
                height=0,
                size_bytes=0,
                status="DRY_RUN",
                message=f"Would save a screenshot in {folder}. Nothing was captured.",
            )

        if delay_seconds > 0:
            await asyncio.sleep(delay_seconds)

        width, height, pixels = await asyncio.to_thread(self._capturer)
        blank = is_flat(pixels)
        png = await asyncio.to_thread(encode_png, width, height, pixels)

        try:
            folder.mkdir(parents=True, exist_ok=True)
            path = self._unused_path(folder)
            path.write_bytes(png)
        except OSError as err:
            raise ScreenshotError(f"Could not save the screenshot in {folder}: {err.strerror or err}") from err

        message = f"Saved a {width}x{height} screenshot as {path.name} in {folder}."
        if blank:
            message += " The picture is a single flat colour, so the screen may be locked, turned off or empty."
        return ScreenshotResultData(
            path=str(path),
            folder=str(folder),
            width=width,
            height=height,
            size_bytes=len(png),
            blank=blank,
            message=message,
        )

    def _unused_path(self, folder: Path) -> Path:
        stamp = self._clock().strftime("%Y-%m-%d_%H-%M-%S")
        path = folder / f"MJ-screenshot-{stamp}.png"
        counter = 2
        while path.exists():  # two in the same second
            path = folder / f"MJ-screenshot-{stamp}-{counter}.png"
            counter += 1
        return path
