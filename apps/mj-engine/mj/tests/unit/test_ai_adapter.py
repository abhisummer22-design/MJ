"""Unit tests for SelfHostedAIAdapter with mocked HTTP interactions."""

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from mj.ai.adapters.self_hosted import SelfHostedAIAdapter
from mj.ai.base import AIRequest, ChatMessagePayload
from mj.core.errors import (
    AIAuthException,
    AIConfigException,
    AIEndpointUnreachableException,
    AIInvalidResponseException,
    AITimeoutException,
)


@pytest.fixture
def mock_httpx_client():
    client = AsyncMock(spec=httpx.AsyncClient)
    return client


@pytest.mark.asyncio
async def test_ai_provider_missing_config():
    """Adapter raises AIConfigException if base_url is omitted."""
    adapter = SelfHostedAIAdapter(base_url=None, client=AsyncMock())
    with pytest.raises(AIConfigException):
        await adapter.generate("Hello")


@pytest.mark.asyncio
async def test_generate_success(mock_httpx_client):
    """Adapter successfully parses OpenAI-compatible response."""
    mock_response = httpx.Response(
        200,
        json={
            "id": "chatcmpl-123",
            "model": "qwen3:14b",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "Hello! I am MJ."},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
        },
        request=httpx.Request("POST", "http://100.64.34.28:11434/v1/chat/completions"),
    )
    mock_httpx_client.post.return_value = mock_response

    adapter = SelfHostedAIAdapter(
        base_url="http://100.64.34.28:11434/v1",
        default_model="qwen3:14b",
        api_key="test-key",
        client=mock_httpx_client,
    )

    req = AIRequest(
        model="qwen3:14b",
        messages=[ChatMessagePayload(role="user", content="Hello")],
    )
    res = await adapter.generate(req)

    assert res.content == "Hello! I am MJ."
    assert res.model == "qwen3:14b"
    assert res.finish_reason == "stop"
    assert res.usage == {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18}

    # Verify authorization header was set
    called_headers = mock_httpx_client.post.call_args[1]["headers"]
    assert called_headers["Authorization"] == "Bearer test-key"


@pytest.mark.asyncio
async def test_auth_failure_mapping(mock_httpx_client):
    """401/403 status codes map to AIAuthException."""
    mock_response = httpx.Response(
        401,
        text="Unauthorized",
        request=httpx.Request("POST", "http://ai.local/v1/chat/completions"),
    )
    mock_httpx_client.post.return_value = mock_response

    adapter = SelfHostedAIAdapter(
        base_url="http://ai.local/v1",
        api_key="wrong-key",
        client=mock_httpx_client,
    )

    with pytest.raises(AIAuthException) as exc_info:
        await adapter.generate("Hello")
    assert exc_info.value.code == "AI_AUTH_FAILED"
    # Ensure key not leaked in exception
    assert "wrong-key" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_timeout_handling(mock_httpx_client):
    """httpx.TimeoutException maps to AITimeoutException after retries."""
    mock_httpx_client.post.side_effect = httpx.TimeoutException("Connection timed out")

    adapter = SelfHostedAIAdapter(
        base_url="http://ai.local/v1",
        timeout=5,
        max_retries=1,
        client=mock_httpx_client,
    )

    with patch("asyncio.sleep", new_callable=AsyncMock):
        with pytest.raises(AITimeoutException) as exc_info:
            await adapter.generate("Hello")
        assert exc_info.value.code == "AI_TIMEOUT"


@pytest.mark.asyncio
async def test_connection_error_mapping(mock_httpx_client):
    """httpx.ConnectError maps to AIEndpointUnreachableException."""
    mock_httpx_client.post.side_effect = httpx.ConnectError("Failed to connect")

    adapter = SelfHostedAIAdapter(
        base_url="http://100.64.0.99:11434/v1",
        max_retries=1,
        client=mock_httpx_client,
    )

    with patch("asyncio.sleep", new_callable=AsyncMock):
        with pytest.raises(AIEndpointUnreachableException) as exc_info:
            await adapter.generate("Hello")
        assert exc_info.value.code == "AI_ENDPOINT_UNREACHABLE"


@pytest.mark.asyncio
async def test_invalid_json_response(mock_httpx_client):
    """Non-JSON response maps to AIInvalidResponseException."""
    mock_response = httpx.Response(
        200,
        text="<html>Service Unavailable Gateway</html>",
        request=httpx.Request("POST", "http://ai.local/v1/chat/completions"),
    )
    mock_httpx_client.post.return_value = mock_response

    adapter = SelfHostedAIAdapter(
        base_url="http://ai.local/v1",
        client=mock_httpx_client,
    )

    with pytest.raises(AIInvalidResponseException) as exc_info:
        await adapter.generate("Hello")
    assert exc_info.value.code == "AI_INVALID_RESPONSE"


@pytest.mark.asyncio
async def test_retry_on_transient_500_succeeds(mock_httpx_client):
    """Adapter retries transient 500 error and succeeds on second attempt."""
    resp_500 = httpx.Response(
        500, text="Internal Error", request=httpx.Request("POST", "http://ai.local/v1/chat/completions")
    )
    resp_200 = httpx.Response(
        200,
        json={
            "model": "qwen3:14b",
            "choices": [{"message": {"role": "assistant", "content": "Recovered!"}}],
        },
        request=httpx.Request("POST", "http://ai.local/v1/chat/completions"),
    )
    mock_httpx_client.post.side_effect = [resp_500, resp_200]

    adapter = SelfHostedAIAdapter(
        base_url="http://ai.local/v1",
        max_retries=2,
        client=mock_httpx_client,
    )

    with patch("asyncio.sleep", new_callable=AsyncMock):
        res = await adapter.generate("Hello")
        assert res.content == "Recovered!"
        assert mock_httpx_client.post.call_count == 2


@pytest.mark.asyncio
async def test_health_check_states(mock_httpx_client):
    """Health check properly distinguishes ONLINE, AUTH_FAILED, and OFFLINE."""
    # 1. ONLINE
    mock_httpx_client.get.return_value = httpx.Response(
        200, json={"data": []}, request=httpx.Request("GET", "http://ai.local/v1/models")
    )
    adapter = SelfHostedAIAdapter(base_url="http://ai.local/v1", client=mock_httpx_client)
    status = await adapter.health_check()
    assert status.status == "ONLINE"
    assert status.reachable is True

    # 2. AUTH_FAILED
    mock_httpx_client.get.return_value = httpx.Response(
        401, text="Unauthorized", request=httpx.Request("GET", "http://ai.local/v1/models")
    )
    status = await adapter.health_check()
    assert status.status == "AUTH_FAILED"
    assert status.reachable is False

    # 3. OFFLINE
    mock_httpx_client.get.side_effect = httpx.ConnectError("Refused")
    status = await adapter.health_check()
    assert status.status == "OFFLINE"
    assert status.reachable is False

    # 4. CONFIG_ERROR
    empty_adapter = SelfHostedAIAdapter(base_url=None, client=mock_httpx_client)
    status = await empty_adapter.health_check()
    assert status.status == "CONFIG_ERROR"
    assert status.reachable is False
