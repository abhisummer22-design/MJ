"""What the screenshot tool accepts and reports."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ScreenshotArgs(BaseModel):
    """Arguments of system.screenshot."""

    delay_seconds: int = Field(
        default=0,
        ge=0,
        le=10,
        description="Seconds to wait before capturing",
    )


class ScreenshotResultData(BaseModel):
    """What system.screenshot reports."""

    path: str = Field(..., description="Where the PNG was saved")
    folder: str = Field(..., description="The folder it is in")
    width: int = Field(..., description="Width in pixels")
    height: int = Field(..., description="Height in pixels")
    size_bytes: int = Field(..., description="Size of the file")
    blank: bool = Field(
        default=False,
        description="True if the picture is one flat colour, usually because the screen is locked or off",
    )
    status: str = Field(default="COMPLETED", description="COMPLETED or DRY_RUN")
    message: str = Field(..., description="One sentence saying what happened")
