"""Domain model for user confirmation requests and authorization gating."""

from datetime import datetime

from pydantic import BaseModel, Field

from mj.domain.common import ConfirmationID, StepID, TaskID, utc_now
from mj.domain.enums import ConfirmationStatus, RiskLevel


class ConfirmationRequest(BaseModel):
    """Explicit human-in-the-loop authorization request before high-risk execution."""

    confirmation_id: ConfirmationID = Field(..., min_length=1, description="Unique confirmation identifier")
    task_id: TaskID | None = Field(default=None, description="Associated Task ID if gated within a workflow")
    step_id: StepID | None = Field(default=None, description="Associated Step ID")
    action: str = Field(..., min_length=1, description="Action verb (e.g. 'delete_file', 'send_email')")
    target: str = Field(..., min_length=1, description="Target entity or resource (e.g. 'G:\\data\\file.txt')")
    risk_level: RiskLevel = Field(
        default=RiskLevel.MEDIUM,
        description="Assessed risk tier triggering confirmation",
    )
    reason: str = Field(
        ..., min_length=1, description="Clear plain-language explanation of why confirmation is required"
    )
    status: ConfirmationStatus = Field(
        default=ConfirmationStatus.PENDING,
        description="Current user decision status",
    )
    created_at: datetime = Field(default_factory=utc_now, description="Request creation timestamp")
    expires_at: datetime | None = Field(
        default=None,
        description="Optional timeout timestamp after which request becomes EXPIRED",
    )
