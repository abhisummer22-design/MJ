"""Policy configuration and execution constraints for the Agent Loop."""

from pydantic import BaseModel, Field


class AgentPolicyConfig(BaseModel):
    """Centralized bounded constraints for the continuous Agent Loop."""

    AGENT_MAX_ITERATIONS: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Hard upper bound on loop iterations to prevent infinite execution",
    )
    AGENT_RUN_TIMEOUT_SECONDS: float = Field(
        default=60.0,
        ge=5.0,
        le=300.0,
        description="Maximum wall-clock execution limit for a single agent run",
    )
    AGENT_MAX_RECOVERY_LOOPS: int = Field(
        default=3,
        ge=1,
        le=5,
        description="Maximum self-healing attempts permitted per failed step",
    )
    DEFAULT_STEP_TIMEOUT_SECONDS: float = Field(
        default=20.0,
        ge=2.0,
        le=60.0,
        description="Default timeout per individual tool execution step",
    )
