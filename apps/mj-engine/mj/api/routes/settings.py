"""User-editable AI provider API keys - read (masked) and write, applied live."""

import re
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
    provider_order: str = Field(
        default="primary,groq,gemini",
        description="Comma-separated order the providers are tried in, e.g. 'gemini,primary,groq'",
    )


class UpdateAIKeysRequest(BaseModel):
    """Every field is optional and independent - unset fields are left untouched.

    An explicit empty string clears that provider's key rather than being ignored.
    """

    primary_api_key: str | None = None
    groq_api_key: str | None = None
    gemini_api_key: str | None = None
    provider_order: str | None = Field(
        default=None,
        description="Which providers answer first, e.g. 'gemini,primary,groq'. Names not listed are not used.",
    )
    gemini_model: str | None = Field(
        default=None, description="Gemini model id, e.g. 'gemini-3.6-flash'. Empty restores the default."
    )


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


KNOWN_PROVIDERS = ("primary", "groq", "gemini")
_GEMINI_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
DEFAULT_GEMINI_MODEL = "gemini-3.6-flash"


def _parse_provider_order(raw: str) -> str:
    """Normalise a submitted provider order, refusing one that names nothing MJ can use.

    Unknown names would only be ignored by the provider factory, which turns a typo such as 'gemni' into a
    silently different order. Refusing it here tells the user instead.
    """
    names: list[str] = []
    for part in raw.split(","):
        name = part.strip().lower()
        if not name:
            continue
        if name not in KNOWN_PROVIDERS:
            raise InvalidRequestException(
                f"Unknown AI provider '{name}'. Use any of: {', '.join(KNOWN_PROVIDERS)}."
            )
        if name not in names:
            names.append(name)
    if not names:
        raise InvalidRequestException("Give at least one provider, e.g. 'gemini,primary'.")
    return ",".join(names)


def _parse_gemini_model(raw: str) -> str:
    """A Gemini model id as the OpenAI-compatible endpoint takes it (no 'models/' prefix), or the default."""
    model = raw.strip()
    model = model.removeprefix("models/")
    if not model:
        return DEFAULT_GEMINI_MODEL
    if not _GEMINI_MODEL_RE.match(model):
        raise InvalidRequestException(f"'{raw.strip()}' does not look like a Gemini model id, e.g. gemini-3.6-flash.")
    return model


def _build_status(settings: Settings) -> AIKeysStatusResponse:
    return AIKeysStatusResponse(
        provider_order=settings.AI_PROVIDER_ORDER,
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

    # Parsed before anything is applied, like the keys: a bad order or model id rejects the whole request.
    order = _parse_provider_order(provided["provider_order"] or "") if "provider_order" in provided else None
    gemini_model = _parse_gemini_model(provided["gemini_model"] or "") if "gemini_model" in provided else None

    env_updates: dict[str, str | None] = {}
    for field, value in parsed.items():
        env_key = _FIELD_TO_ENV_KEY[field]
        setattr(settings, env_key, value)
        env_updates[env_key] = value
    if order is not None:
        settings.AI_PROVIDER_ORDER = order
        env_updates["AI_PROVIDER_ORDER"] = order
    if gemini_model is not None:
        settings.AI_GEMINI_MODEL = gemini_model
        env_updates["AI_GEMINI_MODEL"] = gemini_model

    if env_updates:
        update_env_file(ENV_FILE_PATH.resolve(), env_updates)

    return _build_status(settings)
