"""Unit tests for the /settings/ai-keys endpoints."""

from collections.abc import Generator
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from mj.ai.base import AIHealthStatus
from mj.core.config import Settings
from mj.main import create_app


@pytest.fixture
def settings_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[tuple, None, None]:
    """A TestClient wired to an isolated, disposable .env file (never the real project one)."""
    env_path = tmp_path / ".env"
    monkeypatch.setattr("mj.api.routes.settings.ENV_FILE_PATH", env_path)

    settings = Settings(
        APP_NAME="MJ-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        AI_BASE_URL="http://127.0.0.1:8000/v1",
        AI_API_KEY="primary-key",
        AI_GROQ_API_KEY=None,
        AI_GEMINI_API_KEY=None,
    )
    app = create_app(settings=settings)
    with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as client:
        yield client, app, env_path


def _mock_health(status: str, reachable: bool):
    return patch(
        "mj.ai.adapters.self_hosted.SelfHostedAIAdapter.health_check",
        new_callable=AsyncMock,
        return_value=AIHealthStatus(status=status, reachable=reachable),
    )


def test_get_ai_keys_status_reports_configured_and_unconfigured(settings_client: tuple) -> None:
    client, _app, _env_path = settings_client

    response = client.get("/settings/ai-keys")

    assert response.status_code == 200
    data = response.json()
    assert data["primary"]["configured"] is True
    assert data["primary"]["key_preview"].endswith("-key")
    assert data["groq"]["configured"] is False
    assert data["groq"]["key_preview"] is None
    assert data["gemini"]["configured"] is False
    assert "primary-key" not in response.text


def test_update_ai_keys_sets_key_live_and_persists_to_disk(settings_client: tuple) -> None:
    client, app, env_path = settings_client

    with _mock_health("ONLINE", True):
        response = client.put("/settings/ai-keys", json={"groq_api_key": "gsk_newkey123"})

    assert response.status_code == 200
    data = response.json()
    assert data["groq"]["configured"] is True
    assert "gsk_newkey123" not in response.text

    # Applied to the live settings object immediately - no restart needed.
    assert app.state.settings.AI_GROQ_API_KEY == "gsk_newkey123"

    # Persisted so it survives a restart.
    assert "AI_GROQ_API_KEY=gsk_newkey123" in env_path.read_text(encoding="utf-8")


def test_update_ai_keys_leaves_unset_fields_untouched(settings_client: tuple) -> None:
    client, app, _env_path = settings_client

    with _mock_health("ONLINE", True):
        response = client.put("/settings/ai-keys", json={"groq_api_key": "gsk_x"})

    assert response.status_code == 200
    assert app.state.settings.AI_API_KEY == "primary-key"


def test_update_ai_keys_empty_string_clears_key_without_validating(settings_client: tuple) -> None:
    client, app, _env_path = settings_client
    with _mock_health("ONLINE", True):
        client.put("/settings/ai-keys", json={"groq_api_key": "gsk_x"})

    with _mock_health("ONLINE", True) as mock_hc:
        response = client.put("/settings/ai-keys", json={"groq_api_key": ""})
        mock_hc.assert_not_called()  # clearing never needs a live probe

    assert response.status_code == 200
    assert response.json()["groq"]["configured"] is False
    assert app.state.settings.AI_GROQ_API_KEY is None


def test_update_ai_keys_rejects_key_on_auth_failure(settings_client: tuple) -> None:
    client, app, env_path = settings_client

    with _mock_health("AUTH_FAILED", False):
        response = client.put("/settings/ai-keys", json={"gemini_api_key": "gsk_wrong_provider_key"})

    assert response.status_code == 400
    assert "rejected this key" in response.json()["error"]["message"].lower()

    # Rejected key must not be applied live or persisted anywhere.
    assert app.state.settings.AI_GEMINI_API_KEY is None
    assert not env_path.exists() or "AI_GEMINI_API_KEY" not in env_path.read_text(encoding="utf-8")


def test_update_ai_keys_rejects_key_on_invalid_response(settings_client: tuple) -> None:
    """Some providers (Gemini's OpenAI-compat layer, verified live) reject a bad key with a
    plain 400 rather than 401/403 - that must be treated as a rejection too, not accepted."""
    client, app, env_path = settings_client

    with _mock_health("INVALID_RESPONSE", False):
        response = client.put("/settings/ai-keys", json={"gemini_api_key": "wrong-provider-key"})

    assert response.status_code == 400
    assert app.state.settings.AI_GEMINI_API_KEY is None
    assert not env_path.exists() or "AI_GEMINI_API_KEY" not in env_path.read_text(encoding="utf-8")


def test_update_ai_keys_accepts_key_when_provider_unreachable(settings_client: tuple) -> None:
    """A network-level failure (service down/unreachable) doesn't prove the key is wrong,
    so it's saved anyway rather than blocking on an inconclusive probe."""
    client, app, env_path = settings_client

    with _mock_health("OFFLINE", False):
        response = client.put("/settings/ai-keys", json={"groq_api_key": "gsk_maybe_fine"})

    assert response.status_code == 200
    assert app.state.settings.AI_GROQ_API_KEY == "gsk_maybe_fine"
    assert "AI_GROQ_API_KEY=gsk_maybe_fine" in env_path.read_text(encoding="utf-8")


def test_update_ai_keys_skips_validation_when_provider_not_configured(settings_client: tuple) -> None:
    """No AI_BASE_URL set for this provider yet -> nothing to probe against, so it's skipped."""
    client, app, _env_path = settings_client
    app.state.settings.AI_BASE_URL = None

    with _mock_health("ONLINE", True) as mock_hc:
        response = client.put("/settings/ai-keys", json={"primary_api_key": "some-key"})
        mock_hc.assert_not_called()

    assert response.status_code == 200
    assert app.state.settings.AI_API_KEY == "some-key"


def test_update_ai_keys_rejects_whole_batch_if_one_field_fails(settings_client: tuple) -> None:
    """Multiple fields in one request: any auth failure blocks all of them - no half-apply."""
    client, app, env_path = settings_client

    async def fake_health_check(self):
        if self.api_key == "bad-groq-key":
            return AIHealthStatus(status="AUTH_FAILED", reachable=False)
        return AIHealthStatus(status="ONLINE", reachable=True)

    with patch("mj.ai.adapters.self_hosted.SelfHostedAIAdapter.health_check", fake_health_check):
        response = client.put(
            "/settings/ai-keys",
            json={"groq_api_key": "bad-groq-key", "gemini_api_key": "good-gemini-key"},
        )

    assert response.status_code == 400
    assert app.state.settings.AI_GROQ_API_KEY is None
    assert app.state.settings.AI_GEMINI_API_KEY is None
    assert not env_path.exists() or "AI_GEMINI_API_KEY" not in env_path.read_text(encoding="utf-8")


# ==========================================
# Which AI answers first, and Gemini's model
# ==========================================


def test_status_reports_the_provider_order(settings_client: tuple) -> None:
    client, _app, _env_path = settings_client

    assert client.get("/settings/ai-keys").json()["provider_order"] == "primary,groq,gemini"


def test_provider_order_is_applied_live_and_persisted(settings_client: tuple) -> None:
    client, app, env_path = settings_client

    response = client.put("/settings/ai-keys", json={"provider_order": "gemini,primary,groq"})

    assert response.status_code == 200
    assert response.json()["provider_order"] == "gemini,primary,groq"
    assert app.state.settings.AI_PROVIDER_ORDER == "gemini,primary,groq"
    assert "AI_PROVIDER_ORDER=gemini,primary,groq" in env_path.read_text(encoding="utf-8")


def test_provider_order_is_normalised(settings_client: tuple) -> None:
    client, app, _env_path = settings_client

    response = client.put("/settings/ai-keys", json={"provider_order": " Gemini , primary,,GEMINI ,groq "})

    assert response.status_code == 200
    assert app.state.settings.AI_PROVIDER_ORDER == "gemini,primary,groq"


def test_a_new_order_changes_which_provider_is_tried_first(settings_client: tuple) -> None:
    """The point of the setting: with a Gemini key saved, Gemini can be asked before the local model."""
    from mj.ai import get_ai_provider

    client, app, _env_path = settings_client
    with _mock_health("ONLINE", True):
        client.put("/settings/ai-keys", json={"gemini_api_key": "gemini-key"})
    first_before = next(name for name, _ in get_ai_provider(app.state.settings)._candidates)

    client.put("/settings/ai-keys", json={"provider_order": "gemini,primary"})
    first_after = next(name for name, _ in get_ai_provider(app.state.settings)._candidates)

    assert (first_before, first_after) == ("primary", "gemini")


@pytest.mark.parametrize("order", ["gemni,primary", "gemini,openai", "", " , "])
def test_a_provider_order_naming_nothing_usable_is_refused(settings_client: tuple, order: str) -> None:
    client, app, env_path = settings_client

    response = client.put("/settings/ai-keys", json={"provider_order": order})

    assert response.status_code == 400
    assert app.state.settings.AI_PROVIDER_ORDER == "primary,groq,gemini"
    assert not env_path.exists() or "AI_PROVIDER_ORDER" not in env_path.read_text(encoding="utf-8")


def test_a_bad_order_rejects_the_whole_request_including_a_good_key(settings_client: tuple) -> None:
    client, app, _env_path = settings_client

    with _mock_health("ONLINE", True):
        response = client.put("/settings/ai-keys", json={"gemini_api_key": "good-key", "provider_order": "nonsense"})

    assert response.status_code == 400
    assert app.state.settings.AI_GEMINI_API_KEY is None


def test_gemini_model_is_applied_live_and_persisted(settings_client: tuple) -> None:
    client, app, env_path = settings_client

    response = client.put("/settings/ai-keys", json={"gemini_model": "gemini-3.1-pro-preview"})

    assert response.status_code == 200
    assert response.json()["gemini"]["model"] == "gemini-3.1-pro-preview"
    assert app.state.settings.AI_GEMINI_MODEL == "gemini-3.1-pro-preview"
    assert "AI_GEMINI_MODEL=gemini-3.1-pro-preview" in env_path.read_text(encoding="utf-8")


def test_gemini_model_accepts_the_prefixed_form_and_empty_means_the_default(settings_client: tuple) -> None:
    client, app, _env_path = settings_client

    client.put("/settings/ai-keys", json={"gemini_model": "models/gemini-3.8-flash"})
    assert app.state.settings.AI_GEMINI_MODEL == "gemini-3.8-flash"

    client.put("/settings/ai-keys", json={"gemini_model": "  "})
    assert app.state.settings.AI_GEMINI_MODEL == "gemini-3.6-flash"


@pytest.mark.parametrize("model", ["has space", "semi;colon", "../etc", "-leading-dash", "x" * 200])
def test_a_gemini_model_that_is_not_an_id_is_refused(settings_client: tuple, model: str) -> None:
    client, app, _env_path = settings_client

    response = client.put("/settings/ai-keys", json={"gemini_model": model})

    assert response.status_code == 400
    assert app.state.settings.AI_GEMINI_MODEL == "gemini-3.6-flash"


def test_changing_the_order_alone_never_touches_the_keys(settings_client: tuple) -> None:
    client, app, _env_path = settings_client

    client.put("/settings/ai-keys", json={"provider_order": "gemini,primary"})

    assert app.state.settings.AI_API_KEY == "primary-key"


def test_settings_endpoints_require_auth() -> None:
    settings = Settings(APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)

    with TestClient(app) as client:
        assert client.get("/settings/ai-keys").status_code == 401
        assert client.put("/settings/ai-keys", json={"groq_api_key": "x"}).status_code == 401
