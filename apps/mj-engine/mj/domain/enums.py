"""Core domain enumeration definitions for MJ Assistant."""

from enum import Enum


class IntentType(str, Enum):
    """Categorization of user prompt intent."""

    CHAT = "CHAT"
    SYSTEM_ACTION = "SYSTEM_ACTION"
    FILE_ACTION = "FILE_ACTION"
    BROWSER_ACTION = "BROWSER_ACTION"
    WEB_SEARCH = "WEB_SEARCH"
    GMAIL_ACTION = "GMAIL_ACTION"
    MEMORY_QUERY = "MEMORY_QUERY"
    MEMORY_UPDATE = "MEMORY_UPDATE"
    MULTI_STEP_TASK = "MULTI_STEP_TASK"
    CANCEL_TASK = "CANCEL_TASK"
    PAUSE_TASK = "PAUSE_TASK"
    RESUME_TASK = "RESUME_TASK"
    UNKNOWN = "UNKNOWN"


class DecisionType(str, Enum):
    """Reasoning decision classification."""

    DIRECT_ANSWER = "DIRECT_ANSWER"
    MEMORY_LOOKUP = "MEMORY_LOOKUP"
    WEB_SEARCH = "WEB_SEARCH"
    SYSTEM_TOOL = "SYSTEM_TOOL"
    BROWSER_TOOL = "BROWSER_TOOL"
    GMAIL_TOOL = "GMAIL_TOOL"
    MULTI_STEP_TASK = "MULTI_STEP_TASK"
    ASK_CLARIFICATION = "ASK_CLARIFICATION"
    REFUSE_UNSAFE_ACTION = "REFUSE_UNSAFE_ACTION"


class RiskLevel(str, Enum):
    """Operational risk level of an action or tool execution."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class SideEffectType(str, Enum):
    """Classification of action side-effects."""

    NO_SIDE_EFFECT = "NO_SIDE_EFFECT"
    READ_ONLY = "READ_ONLY"
    REVERSIBLE_SIDE_EFFECT = "REVERSIBLE_SIDE_EFFECT"
    IRREVERSIBLE_SIDE_EFFECT = "IRREVERSIBLE_SIDE_EFFECT"
    EXTERNAL_COMMUNICATION = "EXTERNAL_COMMUNICATION"
    UNKNOWN = "UNKNOWN"


class ToolStatus(str, Enum):
    """Execution status of a tool invocation."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"
    DENIED = "DENIED"
    CANCELLED = "CANCELLED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"


class VerificationStatus(str, Enum):
    """Verification outcome of an action or tool result."""

    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"
    PARTIAL = "PARTIAL"
    UNSUPPORTED = "UNSUPPORTED"
    STALE = "STALE"


class TaskStatus(str, Enum):
    """Lifecycle state of an orchestrator Task."""

    CREATED = "CREATED"
    PLANNING = "PLANNING"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    INTERRUPTED = "INTERRUPTED"
    WAITING_USER = "WAITING_USER"
    VERIFYING = "VERIFYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class TaskStepStatus(str, Enum):
    """Lifecycle state of an individual Task step."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"


class TaskPriority(str, Enum):
    """Task scheduling priority."""

    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class MemoryCategory(str, Enum):
    """Classification of long-term memory records."""

    PREFERENCE = "PREFERENCE"
    FACT = "FACT"
    PROJECT_CONTEXT = "PROJECT_CONTEXT"
    WORKFLOW = "WORKFLOW"
    IMPORTANT_CONTEXT = "IMPORTANT_CONTEXT"
    OTHER = "OTHER"


class ConfirmationStatus(str, Enum):
    """User confirmation response status."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
