"""Unit tests for the /memories endpoints (Phase 6.9)."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from mj.core.config import Settings
from mj.domain.enums import MemoryCategory
from mj.main import create_app
from mj.memory import MemoryCandidate, MemoryService, MemorySource
from mj.persistence.database import get_db_manager


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    settings = Settings(
        APP_NAME="MJ-Memories-Test",
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
    )
    app = create_app(settings=settings)
    with TestClient(app, headers={"X-MJ-Token": app.state.token_manager.token}) as c:
        yield c


async def _remember(content: str, normalized: str, category: MemoryCategory = MemoryCategory.FACT) -> str:
    async with get_db_manager().session() as db:
        record, _ = await MemoryService(db).remember(
            MemoryCandidate(
                category=category,
                content=content,
                normalized_content=normalized,
                importance=0.8,
                source=MemorySource.USER_EXPLICIT,
            )
        )
        return record.id


@pytest.mark.asyncio
async def test_list_shows_what_mj_remembers(client: TestClient):
    await _remember("Primary browser is Chrome.", "primary browser chrome")

    body = client.get("/memories").json()

    assert body["total"] == 1
    assert body["memories"][0]["content"] == "Primary browser is Chrome."
    assert body["memories"][0]["status"] == "ACTIVE"


@pytest.mark.asyncio
async def test_list_filters_by_category(client: TestClient):
    await _remember("Primary browser is Chrome.", "primary browser chrome", MemoryCategory.PREFERENCE)
    await _remember("User location is Delhi.", "user location delhi", MemoryCategory.FACT)

    body = client.get("/memories", params={"category": "PREFERENCE"}).json()

    assert [m["category"] for m in body["memories"]] == ["PREFERENCE"]


def test_list_is_empty_when_nothing_is_remembered(client: TestClient):
    body = client.get("/memories").json()

    assert body == {"memories": [], "total": 0}


@pytest.mark.asyncio
async def test_forgetting_stops_a_memory_being_listed(client: TestClient):
    memory_id = await _remember("Primary browser is Chrome.", "primary browser chrome")

    res = client.delete(f"/memories/{memory_id}")

    assert res.status_code == 200
    assert res.json() == {"memory_id": memory_id, "permanent": False}
    assert client.get("/memories").json()["total"] == 0
    # Soft delete by default: the record is still there, marked forgotten.
    assert client.get("/memories", params={"status": "FORGOTTEN"}).json()["total"] == 1


@pytest.mark.asyncio
async def test_permanent_delete_removes_the_record(client: TestClient):
    memory_id = await _remember("Primary browser is Chrome.", "primary browser chrome")

    client.delete(f"/memories/{memory_id}", params={"permanent": True})

    assert client.get("/memories", params={"status": "FORGOTTEN"}).json()["total"] == 0
    assert client.get("/memories").json()["total"] == 0


def test_forgetting_an_unknown_memory_is_404(client: TestClient):
    assert client.delete("/memories/mem_nope").status_code == 404


def test_memories_require_auth():
    settings = Settings(APP_NAME="MJ-Memories-Test", APP_ENV="test", DATABASE_URL="sqlite+aiosqlite:///:memory:")
    app = create_app(settings=settings)

    with TestClient(app) as unauthenticated:
        assert unauthenticated.get("/memories").status_code == 401
