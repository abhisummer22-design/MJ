"""Domain and data transfer models for Visual Grounding and DOM Observation (Phase 2.18)."""

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(UTC)


class GroundingMethod(str, Enum):
    """Method used to ground the element target."""

    DOM = "DOM"
    VISUAL = "VISUAL"
    FUSED = "FUSED"


class ConfidenceLevel(str, Enum):
    """Confidence classification for target grounding."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class GroundingStatus(str, Enum):
    """Status outcomes for visual and DOM grounding operations."""

    SUCCESS = "SUCCESS"
    TARGET_NOT_VISIBLE = "TARGET_NOT_VISIBLE"
    TARGET_AMBIGUOUS = "TARGET_AMBIGUOUS"
    TARGET_LOW_CONFIDENCE = "TARGET_LOW_CONFIDENCE"
    TARGET_OBSCURED = "TARGET_OBSCURED"
    TARGET_COORDINATE_INVALID = "TARGET_COORDINATE_INVALID"
    VIEWPORT_STATE_STALE = "VIEWPORT_STATE_STALE"
    FAILED = "FAILED"


class BoundingBox(BaseModel):
    """Viewport-relative bounding box in pixels."""

    x: float = Field(..., description="Top-left X coordinate in viewport CSS pixels")
    y: float = Field(..., description="Top-left Y coordinate in viewport CSS pixels")
    width: float = Field(..., ge=0.0, description="Width of bounding box in pixels")
    height: float = Field(..., ge=0.0, description="Height of bounding box in pixels")

    @property
    def center_x(self) -> float:
        return round(self.x + (self.width / 2.0), 2)

    @property
    def center_y(self) -> float:
        return round(self.y + (self.height / 2.0), 2)

    def contains(self, px: float, py: float) -> bool:
        """Check if point (px, py) is strictly inside this bounding box."""
        return self.x <= px <= (self.x + self.width) and self.y <= py <= (self.y + self.height)


class Point(BaseModel):
    """Coordinate point in viewport space."""

    x: float = Field(..., description="X coordinate")
    y: float = Field(..., description="Y coordinate")


class GroundingCandidate(BaseModel):
    """A detected interactive candidate element from DOM or visual observation."""

    element_id: str = Field(..., description="Unique element identifier or selector")
    role: str = Field(default="unknown", description="Accessible role (button, link, input, etc.)")
    text: str = Field(default="", description="Visible or accessible text")
    bounding_box: BoundingBox = Field(..., description="Calculated viewport bounding box")
    center_x: float = Field(..., description="Center X coordinate")
    center_y: float = Field(..., description="Center Y coordinate")
    dom_reference: str | None = Field(default=None, description="CSS selector or accessible locator")
    visual_reference: str | None = Field(default=None, description="Visual description or bounding hint")
    confidence: ConfidenceLevel = Field(default=ConfidenceLevel.HIGH, description="Confidence category")
    confidence_score: float = Field(default=1.0, ge=0.0, le=1.0, description="Normalized score 0.0 - 1.0")
    visible: bool = Field(default=True, description="Whether element is within active viewport")
    actionable: bool = Field(default=True, description="Whether element is enabled and not obstructed")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Supplementary candidate metadata")


class GroundingRequest(BaseModel):
    """Request specification to ground a natural language or target query to actionable UI elements."""

    query: str = Field(..., min_length=1, description="Target label, description, or action goal")
    session_id: str = Field(default="default", description="Browser session ID")
    tab_id: str | None = Field(default=None, description="Target tab ID")
    viewport_width: int = Field(default=1280, description="Expected viewport width")
    viewport_height: int = Field(default=720, description="Expected viewport height")
    confidence_threshold: float = Field(default=0.60, ge=0.0, le=1.0, description="Minimum confidence cutoff")
    max_candidates: int = Field(default=10, ge=1, le=50, description="Max candidate targets to return")
    target_type: str | None = Field(default=None, description="Filter for element role (button, input, link)")


class GroundingResult(BaseModel):
    """Complete result of visual/DOM target grounding."""

    query: str = Field(..., description="Queried target goal")
    status: GroundingStatus = Field(..., description="Grounding outcome status")
    candidates: list[GroundingCandidate] = Field(default_factory=list, description="Ranked candidate elements")
    selected_candidate: GroundingCandidate | None = Field(default=None, description="Top selected candidate if confident")
    confidence: ConfidenceLevel = Field(default=ConfidenceLevel.LOW, description="Overall confidence level")
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0, description="Overall confidence score [0.0 - 1.0]")
    method: GroundingMethod = Field(default=GroundingMethod.DOM, description="Resolution method utilized")
    verified: bool = Field(default=False, description="Whether candidate target was verified actionable")
    reason: str = Field(default="", description="Explanation of selection or failure reason")
    viewport_width: int = Field(default=1280, description="Active viewport width")
    viewport_height: int = Field(default=720, description="Active viewport height")
    device_scale_factor: float = Field(default=1.0, description="Active device scale factor")
    created_at: datetime = Field(default_factory=utc_now, description="Timestamp of grounding")


class BrowserObservation(BaseModel):
    """Structured perception snapshot combining DOM and visual viewport state."""

    url: str = Field(..., description="Current active webpage URL")
    title: str = Field(default="", description="Current active document title")
    viewport_width: int = Field(default=1280, description="Viewport width in pixels")
    viewport_height: int = Field(default=720, description="Viewport height in pixels")
    scroll_x: float = Field(default=0.0, description="Current horizontal scroll position")
    scroll_y: float = Field(default=0.0, description="Current vertical scroll position")
    visible_elements: list[GroundingCandidate] = Field(default_factory=list, description="Visible actionable candidates")
    headings: list[str] = Field(default_factory=list, description="Visible heading titles")
    page_state_hash: str = Field(default="", description="Hash signature of current viewport layout")
    session_id: str = Field(default="default", description="Browser session ID")
    active_tab_id: str | None = Field(default=None, description="Active tab identifier")
    screenshot_taken: bool = Field(default=False, description="Whether visual screenshot was captured")
    timestamp: datetime = Field(default_factory=utc_now, description="Timestamp of observation")
