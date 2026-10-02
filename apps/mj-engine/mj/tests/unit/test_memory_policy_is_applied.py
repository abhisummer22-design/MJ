"""The memory store must APPLY the policy, not merely expose it.

`evaluate_memory_policy` was well tested - called directly, with each rejection reason asserted. But
nothing proved the store consulted it. Making `MemoryService.remember()` skip the policy entirely
left every test in the suite green, which means a credential would have been written to long-term
memory and persisted into the system prompt of every later turn, with nothing to notice.

So every test here goes through `remember()` and then asks the store what actually survived. The
assertion that matters is the second one: the candidate is absent, not merely reported as rejected.
A store that rejected and then saved anyway would pass a test that only checked the status string.
"""

import pytest
import pytest_asyncio

from mj.memory.models import MemoryCandidate, MemoryCategory, MemorySource
from mj.memory.service import MemoryService
from mj.persistence.database import DatabaseManager

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def db_session():
    """An isolated in-memory database, the same shape the memory tests already use."""
    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    async with manager.session() as session:
        yield session
    await manager.close()


async def _remember(service: MemoryService, candidate: MemoryCandidate) -> tuple[object, str]:
    return await service.remember(candidate)


def _candidate(content: str, **overrides) -> MemoryCandidate:
    kwargs = {
        "category": MemoryCategory.FACT,
        "content": content,
        "normalized_content": content.lower(),
        "importance": 0.8,
        "confidence": 0.9,
        "source": MemorySource.USER_EXPLICIT,
    }
    kwargs.update(overrides)
    return MemoryCandidate(**kwargs)


# ==========================================
# Credentials must never be stored
# ==========================================


@pytest.mark.parametrize(
    "content",
    [
        "my mj_live_abcdefghij0123456789klmnop key is for the desktop",
        "sk-abcdefghij0123456789ABCDEFGHIJ is my openai key",
        "AIzaSyAbcdefghij0123456789ABCDEFGHIJKLMNOPQR google key",
        "bearer abcdefghij0123456789ABCD token for the api",
        "password: hunter2correcthorse",
        "api_key=abcdef1234567890abcdef1234567890",
        "secret_key = abcdef1234567890abcdef",
        "oauth_token=abcdefghij0123456789abcd",
        "-----BEGIN RSA PRIVATE KEY----- and then some",
        "-----BEGIN PRIVATE KEY-----",
    ],
    ids=[
        "mj_live_key",
        "openai_key",
        "google_key",
        "bearer_token",
        "password",
        "api_key",
        "secret_key",
        "oauth_token",
        "rsa_private_key",
        "private_key",
    ],
)
async def test_a_credential_is_not_stored(db_session, content: str):
    """The headline case: a secret the user typed must not become a durable memory."""
    service = MemoryService(db_session)

    record, status = await _remember(service, _candidate(content))

    assert record is None, f"{content[:24]}... was stored"
    assert status == "REJECTED_SENSITIVE_CREDENTIALS"
    assert await service.list_memories() == [], "the credential reached the store"


async def test_a_credential_hidden_in_metadata_is_not_stored(db_session):
    """The content can be innocuous while the secret sits in metadata.

    Policy checks metadata values, but nothing proved the store passed its candidate through with
    metadata intact, so a candidate carrying a key under an innocuous-looking field was untested.
    """
    service = MemoryService(db_session)

    candidate = _candidate(
        "my deployment notes",
        metadata={"note": "api_key=abcdef1234567890abcdef1234567890"},
    )
    record, status = await _remember(service, candidate)

    assert record is None
    assert status == "REJECTED_SENSITIVE_CREDENTIALS"
    assert await service.list_memories() == []


async def test_a_credential_in_normalized_form_alone_is_still_rejected(db_session):
    """The policy checks `content` and `normalized_content` separately; both reach the store."""
    service = MemoryService(db_session)

    candidate = _candidate(
        "my account details",
        normalized_content="password: hunter2correcthorse",
    )
    record, status = await _remember(service, candidate)

    assert record is None
    assert status == "REJECTED_SENSITIVE_CREDENTIALS"
    assert await service.list_memories() == []


# ==========================================
# The other rejections, also through the store
# ==========================================


async def test_transient_chatter_inferred_by_the_assistant_is_not_stored(db_session):
    service = MemoryService(db_session)

    record, status = await _remember(
        service,
        _candidate("hello there", source=MemorySource.ASSISTANT_INFERRED, importance=0.5),
    )

    assert record is None
    assert status == "REJECTED_CASUAL_CHAT"
    assert await service.list_memories() == []


async def test_a_low_confidence_guess_is_not_stored(db_session):
    service = MemoryService(db_session)

    record, status = await _remember(service, _candidate("they might prefer dark mode", confidence=0.1))

    assert record is None
    assert status == "REJECTED_LOW_CONFIDENCE"
    assert await service.list_memories() == []


async def test_a_trivial_assistant_inference_is_not_stored(db_session):
    service = MemoryService(db_session)

    record, status = await _remember(
        service,
        _candidate("the user said something brief", source=MemorySource.ASSISTANT_INFERRED, importance=0.1),
    )

    assert record is None
    assert status == "REJECTED_LOW_IMPORTANCE"
    assert await service.list_memories() == []


# ==========================================
# And the store must still accept what is fine
# ==========================================


async def test_a_real_fact_is_still_stored(db_session):
    """A filter that rejects everything is not a working filter."""
    service = MemoryService(db_session)

    record, status = await _remember(service, _candidate("my name is abhishek"))

    assert record is not None
    assert status == "STORED"
    assert len(await service.list_memories()) == 1


async def test_the_store_reports_why_it_refused(db_session):
    """The status has to reach the caller, or the refusal is invisible to everyone.

    This is the other half of the earlier defect: the save result was discarded at both call sites,
    so a rejection looked exactly like a working system.
    """
    service = MemoryService(db_session)

    _record, status = await _remember(service, _candidate("password: hunter2correcthorse"))

    assert status == "REJECTED_SENSITIVE_CREDENTIALS"