"""Domain DTOs, request/response models, and argument sanitization for confirmation engine."""

import re
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from mj.domain.common import ConfirmationID, TaskID, utc_now
from mj.domain.enums import ConfirmationStatus, RiskLevel

# Sensitive key patterns to redact
SENSITIVE_KEYS_RE = re.compile(
    r"(?i)(password|passwd|secret|token|api_key|apikey|auth|bearer|credential|private_key|privkey|access_key|jwt)"
)

# Sensitive value pattern signatures (e.g. OpenAI sk-, Google AIza, Bearer tokens, MJ live keys)
SENSITIVE_VALUE_PATTERNS = [
    re.compile(r"sk-[a-zA-Z0-9_-]{20,}"),
    re.compile(r"AIza[0-9A-Za-z-_]{35}"),
    re.compile(r"mj_live_[a-zA-Z0-9_-]{16,}"),
    re.compile(r"Bearer\s+[a-zA-Z0-9._-]+", re.IGNORECASE),
]


def sanitize_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """Recursively redact secrets, credentials, tokens, and private keys from confirmation arguments."""
    sanitized: dict[str, Any] = {}

    for k, v in arguments.items():
        if SENSITIVE_KEYS_RE.search(k):
            sanitized[k] = "[REDACTED]"
            continue

        if isinstance(v, str):
            clean_val = v
            for pat in SENSITIVE_VALUE_PATTERNS:
                clean_val = pat.sub("[REDACTED_SECRET]", clean_val)
            sanitized[k] = clean_val
        elif isinstance(v, dict):
            sanitized[k] = sanitize_arguments(v)
        elif isinstance(v, list):
            clean_list = []
            for item in v:
                if isinstance(item, dict):
                    clean_list.append(sanitize_arguments(item))
                elif isinstance(item, str):
                    clean_item = item
                    for pat in SENSITIVE_VALUE_PATTERNS:
                        clean_item = pat.sub("[REDACTED_SECRET]", clean_item)
                    clean_list.append(clean_item)
                else:
                    clean_list.append(item)
            sanitized[k] = clean_list
        else:
            sanitized[k] = v

    return sanitized


class ConfirmationItem(BaseModel):
    """Domain model representing a confirmation request."""

    confirmation_id: ConfirmationID = Field(..., description="Unique confirmation identifier")
    task_id: TaskID | None = Field(default=None, description="Associated Task ID")
    step_id: str | None = Field(default=None, description="Associated Step ID")
    tool_name: str = Field(..., min_length=1, description="Tool requiring confirmation")
    risk_level: RiskLevel = Field(default=RiskLevel.HIGH, description="Assessed risk level")
    title: str = Field(..., min_length=1, description="Human readable action title")
    description: str = Field(..., min_length=1, description="Safe plain-language explanation")
    target: str = Field(..., min_length=1, description="Target resource or entity")
    arguments_summary: dict[str, Any] = Field(default_factory=dict, description="Sanitized arguments")
    status: ConfirmationStatus = Field(default=ConfirmationStatus.PENDING, description="Current status")
    created_at: datetime = Field(default_factory=utc_now, description="Created timestamp")
    expires_at: datetime | None = Field(default=None, description="Expiry timestamp")
    resolved_at: datetime | None = Field(default=None, description="Resolution timestamp")
    resolved_by: str | None = Field(default=None, description="Actor who resolved confirmation")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Supplementary metadata")


class ConfirmationCreateRequest(BaseModel):
    """Request payload for creating a confirmation request."""

    tool_name: str = Field(..., min_length=1)
    risk_level: RiskLevel = Field(default=RiskLevel.HIGH)
    title: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    target: str = Field(..., min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    task_id: str | None = Field(default=None)
    step_id: str | None = Field(default=None)
    expires_in_seconds: int = Field(default=300, ge=10, le=3600, description="Expiration window (10s to 1hr)")
    metadata: dict[str, Any] = Field(default_factory=dict)


class ConfirmationResolveRequest(BaseModel):
    """Request payload for approving or rejecting a confirmation."""

    resolved_by: str = Field(default="user", min_length=1)
    reason: str | None = Field(default=None)


class ConfirmationResponse(BaseModel):
    """Public API response schema for confirmations."""

    confirmation_id: str
    task_id: str | None = None
    step_id: str | None = None
    tool_name: str
    risk_level: str
    title: str
    description: str
    target: str
    arguments_summary: dict[str, Any]
    status: str
    created_at: datetime
    expires_at: datetime | None = None
    resolved_at: datetime | None = None
    resolved_by: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
