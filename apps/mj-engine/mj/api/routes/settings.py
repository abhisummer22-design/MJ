"""User-editable AI provider API keys - read (masked) and write, applied live."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from mj.ai.adapters.self_hosted import SelfHostedAIAdapter
from mj.core.config import Settings, get_settings
from mj.core.env_file import update_env_file
from mj.core.errors import InvalidRequestException
from mj.security.auth import require_auth

router = APIRouter(prefix="/settings", tags=["settings"], dependencies=[Depends(require_auth)])

ENV_FILE_PATH = Path(".env")


def get_current_settings(request: Request) -> Settings:
    """Extract the live settings instance every other route reads from."""
    return getattr(request.app.state, "settings", None) or get_settings()


def _mask(key: str | None) -> str | None:
    """Return a short, safe preview - never enough to reconstruct the real key."""
    if not key or not key.strip():
        return None
    trimmed = key.strip()
    if len(trimmed) <= 4:
        return "*" * len(trimmed)
    return f"{'*' * min(len(trimmed) - 4, 8)}{trimmed[-4:]}"


class ProviderKeyInfo(BaseModel):
    configured: bool = Field(..., description="Whether an API key is currently set for this provider")
    key_preview: str | None = Field(default=None, description="Masked suffix of the key, e.g. '****j0gk'")
    base_url: str = Field(..., description="Endpoint this provider's key is used against")
    model: str = Field(..., description="Model identifier used for this provider")


class AIKeysStatusResponse(BaseModel):
    primary: ProviderKeyInfo
    groq: ProviderKeyInfo
    gemini: ProviderKeyInfo


class UpdateAIKeysRequest(BaseModel):
    """Every field is optional and independent - unset fields are left untouched.

    An explicit empty string clears that provider's key rather than being ignored.
    """

    primary_api_key: str | None = None
    groq_api_key: str | None = None
    gemini_api_key: str | None = None


_FIELD_TO_ENV_KEY = {
    "primary_api_key": "AI_API_KEY",
    "groq_api_key": "AI_GROQ_API_KEY",
    "gemini_api_key": "AI_GEMINI_API_KEY",
}

_FIELD_LABELS = {
    "primary_api_key": "Local Gateway",
    "groq_api_key": "Groq",
    "gemini_api_key": "Gemini",
}


def _provider_endpoint(field: str, settings: Settings) -> tuple[str | None, str]:
    if field == "primary_api_key":
        return settings.AI_BASE_URL, settings.AI_MODEL or ""
    if field == "groq_api_key":
        return settings.AI_GROQ_BASE_URL, settings.AI_GROQ_MODEL
    return settings.AI_GEMINI_BASE_URL, settings.AI_GEMINI_MODEL


async def _validate_key(field: str, value: str, settings: Settings) -> None:
    """Live-probe the candidate key against its provider before it's ever saved.

    Only a real response from the provider rejecting the request blocks the save -
    a network-level failure (offline/timeout, nothing answered at all) doesn't prove
    the key itself is wrong (the local gateway, in particular, is often not running
    yet when its key is entered), so those are let through rather than rejecting a
    key the user can't fix here.

    "Rejecting" isn't always a clean 401/403: providers vary (verified live -
    Gemini's OpenAI-compat endpoint returns a plain 400 "API key not valid" for a
    bad key, not 401), so any non-2xx response the provider actually sent back
    counts (`AUTH_FAILED` or `INVALID_RESPONSE` - see `SelfHostedAIAdapter._discover`),
    not just the auth-specific status.
    """
    base_url, model = _provider_endpoint(field, settings)
    if not base_url:
        return  # nothing configured to validate against yet

    probe = SelfHostedAIAdapter(base_url=base_url, api_key=value, default_model=model, timeout=10, max_retries=0)
    health = await probe.health_check()
    if health.status in ("AUTH_FAILED", "INVALID_RESPONSE"):
        raise InvalidRequestException(
            f"{_FIELD_LABELS[field]} rejected this key ({health.details or health.status}). "
            "Double-check you copied the right key for this provider."
        )


def _build_status(settings: Settings) -> AIKeysStatusResponse:
    return AIKeysStatusResponse(
        primary=ProviderKeyInfo(
            configured=bool(settings.AI_API_KEY and settings.AI_API_KEY.strip()),
            key_preview=_mask(settings.AI_API_KEY),
            base_url=settings.AI_BASE_URL or "",
            model=settings.AI_MODEL or "",
        ),
        groq=ProviderKeyInfo(
            configured=bool(settings.AI_GROQ_API_KEY and settings.AI_GROQ_API_KEY.strip()),
            key_preview=_mask(settings.AI_GROQ_API_KEY),
            base_url=settings.AI_GROQ_BASE_URL,
            model=settings.AI_GROQ_MODEL,
        ),
        gemini=ProviderKeyInfo(
            configured=bool(settings.AI_GEMINI_API_KEY and settings.AI_GEMINI_API_KEY.strip()),
            key_preview=_mask(settings.AI_GEMINI_API_KEY),
            base_url=settings.AI_GEMINI_BASE_URL,
            model=settings.AI_GEMINI_MODEL,
        ),
    )


class GmailCredentialsStatus(BaseModel):
    """Whether Gmail's OAuth client credentials are present. Never returns raw values."""

    configured: bool = Field(..., description="Whether both a client ID and secret are set")
    client_id_preview: str | None = Field(default=None, description="Masked tail of the client ID")
    client_secret_configured: bool = Field(..., description="Whether a client secret is stored")


class UpdateGmailCredentialsRequest(BaseModel):
    """Set or clear the Google OAuth client credentials.

    These identify MJ to Google; they are not the user's Google password, which MJ never
    receives. An explicit empty string clears the value rather than being ignored.
    """

    client_id: str | None = None
    client_secret: str | None = None


def _build_gmail_status(settings: Settings) -> GmailCredentialsStatus:
    client_id = (settings.GMAIL_CLIENT_ID or "").strip()
    client_secret = (settings.GMAIL_CLIENT_SECRET or "").strip()
    return GmailCredentialsStatus(
        configured=bool(client_id and client_secret),
        client_id_preview=_mask(client_id),
        client_secret_configured=bool(client_secret),
    )


@router.get("/gmail", response_model=GmailCredentialsStatus)
async def get_gmail_credentials_status(
    settings: Annotated[Settings, Depends(get_current_settings)],
) -> GmailCredentialsStatus:
    """Report whether Gmail OAuth client credentials are configured."""
    return _build_gmail_status(settings)


@router.put("/gmail", response_model=GmailCredentialsStatus)
async def update_gmail_credentials(
    body: UpdateGmailCredentialsRequest,
    settings: Annotated[Settings, Depends(get_current_settings)],
) -> GmailCredentialsStatus:
    """Store the Google OAuth client credentials used to connect a Gmail account.

    Unlike the AI keys, these are not live-probed: an OAuth client ID cannot be validated
    without running a full consent flow, and the connect step reports a wrong one clearly
    enough ("invalid_client" straight from Google) that a fake check here would add
    nothing but a false sense of verification.
    """
    provided = body.model_dump(exclude_unset=True)
    env_updates: dict[str, str | None] = {}

    for field, env_key in (("client_id", "GMAIL_CLIENT_ID"), ("client_secret", "GMAIL_CLIENT_SECRET")):
        if field not in provided:
            continue
        raw = provided[field]
        value = raw.strip() or None if isinstance(raw, str) else raw
        setattr(settings, env_key, value)
        env_updates[env_key] = value

    if env_updates:
        update_env_file(ENV_FILE_PATH.resolve(), env_updates)
        # The capability the system prompt reads from is derived from these credentials,
        # so refresh it now rather than leaving MJ describing the previous state.
        from mj.tools.system.capabilities import get_default_capability_registry

        get_default_capability_registry().refresh_email_availability()

    return _build_gmail_status(settings)


@router.get("/ai-keys", response_model=AIKeysStatusResponse)
async def get_ai_keys_status(settings: Annotated[Settings, Depends(get_current_settings)]) -> AIKeysStatusResponse:
    """Report which AI providers have a key configured. Never returns a raw key."""
    return _build_status(settings)


@router.put("/ai-keys", response_model=AIKeysStatusResponse)
async def update_ai_keys(
    body: UpdateAIKeysRequest,
    settings: Annotated[Settings, Depends(get_current_settings)],
) -> AIKeysStatusResponse:
    """Update one or more AI provider API keys.

    Mutates the live `Settings` instance in place - the same object every
    other route already reads from `request.app.state.settings` - so the
    change takes effect on the very next request, no restart needed. Also
    writes through to `.env` so it survives one.

    Every non-empty key is live-validated against its own provider (see
    `_validate_key`) before anything is applied. If any field fails that
    check, the whole request is rejected and nothing is saved or persisted -
    never half-apply a batch of key changes.
    """
    provided = body.model_dump(exclude_unset=True)
    parsed: dict[str, str | None] = {}

    for field in _FIELD_TO_ENV_KEY:
        if field not in provided:
            continue
        raw = provided[field]
        value = raw.strip() or None if isinstance(raw, str) else raw
        parsed[field] = value
        if value:
            await _validate_key(field, value, settings)

    env_updates: dict[str, str | None] = {}
    for field, value in parsed.items():
        env_key = _FIELD_TO_ENV_KEY[field]
        setattr(settings, env_key, value)
        env_updates[env_key] = value

    if env_updates:
        update_env_file(ENV_FILE_PATH.resolve(), env_updates)

    return _build_status(settings)
