"""Comprehensive unit and scenario tests for Long-Term Memory Foundation (Phase 1 / Step 1.6)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio

from mj.domain.enums import MemoryCategory
from mj.memory import (
    MemoryCandidate,
    MemoryExtractor,
    MemoryManager,
    MemoryService,
    MemorySource,
    contains_sensitive_data,
    evaluate_memory_policy,
)
from mj.memory.extractor import previous_user_message
from mj.persistence.database import DatabaseManager


@pytest_asyncio.fixture
async def test_db_manager():
    """Create an isolated in-memory SQLite database manager for each test."""
    manager = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await manager.init_db()
    yield manager
    await manager.close()


@pytest_asyncio.fixture
async def db_session(test_db_manager):
    """Yield an isolated session within the test in-memory database."""
    async with test_db_manager.session() as session:
        yield session


# ==========================================
# 1. Store / CRUD Operations
# ==========================================


@pytest.mark.asyncio
async def test_memory_crud_lifecycle(db_session):
    """Test basic create, get, update, and delete operations."""
    service = MemoryService(db_session)

    candidate = MemoryCandidate(
        category=MemoryCategory.FACT,
        content="MJ runs locally on Windows.",
        normalized_content="mj runs locally on windows",
        importance=0.8,
        source=MemorySource.USER_EXPLICIT,
    )

    record, status = await service.remember(candidate)
    assert status == "STORED"
    assert record is not None
    assert record.id.startswith("mem_")

    # Get
    fetched = await service.get(record.id)
    assert fetched is not None
    assert fetched.content == "MJ runs locally on Windows."

    # Update
    updated = await service.update(record.id, content="MJ runs locally on Windows 11.", importance=0.85)
    assert updated is not None
    assert updated.content == "MJ runs locally on Windows 11."
    assert updated.importance == 0.85

    # Delete
    deleted = await service.delete(record.id)
    assert deleted is True
    assert await service.get(record.id) is None


# ==========================================
# 2. Categories Verification
# ==========================================


@pytest.mark.asyncio
async def test_memory_categories(db_session):
    """All domain memory categories persist and filter accurately."""
    service = MemoryService(db_session)

    categories = [
        (MemoryCategory.PREFERENCE, "Dark mode preference", "dark mode preference"),
        (MemoryCategory.FACT, "User name is Abhishek", "user name is abhishek"),
        (MemoryCategory.PROJECT_CONTEXT, "AIQA project uses Python", "aiqa project uses python"),
        (MemoryCategory.WORKFLOW, "Run test before commit", "run test before commit"),
        (MemoryCategory.IMPORTANT_CONTEXT, "Server port is 8765", "server port is 8765"),
        (MemoryCategory.OTHER, "Misc note", "misc note"),
    ]

    for cat, content, norm in categories:
        cand = MemoryCandidate(category=cat, content=content, normalized_content=norm)
        rec, status = await service.remember(cand)
        assert status == "STORED"
        assert rec is not None
        assert rec.category == cat.value

    # Filter by category
    prefs = await service.list_memories(category=MemoryCategory.PREFERENCE)
    assert len(prefs) == 1
    assert prefs[0].content == "Dark mode preference"


# ==========================================
# 3. Explicit Memory Extraction
# ==========================================


def test_explicit_memory_extractor():
    """Extractor parses user statements into structured candidates."""
    extractor = MemoryExtractor()

    # 1. Language Preference
    c1 = extractor.extract_candidate("Remember that I prefer Hinglish")
    assert c1 is not None
    assert c1.category == MemoryCategory.PREFERENCE
    assert c1.subject_key == "preferred_language"
    assert "Hinglish" in c1.content

    # 2. Browser Preference (Hinglish)
    c2 = extractor.extract_candidate("Yaad rakhna mera primary browser Chrome hai")
    assert c2 is not None
    assert c2.category == MemoryCategory.PREFERENCE
    assert c2.subject_key == "preferred_browser"
    assert "Chrome" in c2.content

    # 3. Project Context
    c3 = extractor.extract_candidate("Main AIQA project par kaam kar raha hoon")
    assert c3 is not None
    assert c3.category == MemoryCategory.PROJECT_CONTEXT
    assert "AIQA" in c3.content

    # 4. Tech Stack Context
    c4 = extractor.extract_candidate("AIQA ka main backend Python mein hai")
    assert c4 is not None
    assert c4.category == MemoryCategory.PROJECT_CONTEXT
    assert "Python" in c4.content


# ==========================================
# 4. Ignore Casual / Temporary Info
# ==========================================


def test_ignore_casual_chit_chat_policy():
    """Transient chit-chat is rejected by baseline memory policy."""
    cand = MemoryCandidate(
        category=MemoryCategory.FACT,
        content="Today I am tired",
        normalized_content="today i am tired",
        importance=0.1,
        source=MemorySource.ASSISTANT_INFERRED,
    )
    is_allowed, reason = evaluate_memory_policy(cand)
    assert not is_allowed
    assert reason in {"REJECTED_CASUAL_CHAT", "REJECTED_LOW_IMPORTANCE"}


# ==========================================
# 5. Deduplication
# ==========================================


@pytest.mark.asyncio
async def test_memory_deduplication(db_session):
    """Submitting identical memory candidate touches record without creating duplicate."""
    service = MemoryService(db_session)

    cand = MemoryCandidate(
        category=MemoryCategory.PREFERENCE,
        content="Primary browser is Chrome.",
        normalized_content="primary browser chrome",
        importance=0.9,
    )

    rec1, status1 = await service.remember(cand)
    assert status1 == "STORED"

    # Same memory again
    rec2, status2 = await service.remember(cand)
    assert status2 == "DEDUPLICATED"
    assert rec2.id == rec1.id

    # Verify count is 1
    all_records = await service.list_memories()
    assert len(all_records) == 1


# ==========================================
# 6. Conflict & Superseding
# ==========================================


@pytest.mark.asyncio
async def test_memory_conflict_and_superseding(db_session):
    """New preference on the same subject supersedes the earlier memory."""
    service = MemoryService(db_session)

    # 1. Initial Preference
    cand1 = MemoryCandidate(
        category=MemoryCategory.PREFERENCE,
        content="Primary browser is Chrome.",
        normalized_content="primary browser chrome",
        subject_key="preferred_browser",
        importance=0.9,
    )
    rec1, _ = await service.remember(cand1)
    assert rec1.status == "ACTIVE"

    # 2. Conflicting User Update: "Ab Edge primary browser hai"
    cand2 = MemoryCandidate(
        category=MemoryCategory.PREFERENCE,
        content="Primary browser is Edge.",
        normalized_content="primary browser edge",
        subject_key="preferred_browser",
        importance=0.9,
    )
    rec2, status2 = await service.remember(cand2)
    assert status2 == "STORED"
    assert rec2.status == "ACTIVE"

    # Verify rec1 is now SUPERSEDED
    old_rec = await service.get(rec1.id)
    assert old_rec.status == "SUPERSEDED"

    # Active search only returns rec2
    active_mems = await service.list_memories(category=MemoryCategory.PREFERENCE, status="ACTIVE")
    assert len(active_mems) == 1
    assert "Edge" in active_mems[0].content


# ==========================================
# 7. Search & Retrieval Ranking
# ==========================================


@pytest.mark.asyncio
async def test_memory_search_and_ranking(db_session):
    """Lexical token search ranks matches by relevance, importance, and trust."""
    service = MemoryService(db_session)

    await service.remember(
        MemoryCandidate(
            category=MemoryCategory.PREFERENCE,
            content="Primary browser is Chrome.",
            normalized_content="primary browser chrome",
            importance=0.9,
            source=MemorySource.USER_EXPLICIT,
        )
    )
    await service.remember(
        MemoryCandidate(
            category=MemoryCategory.PROJECT_CONTEXT,
            content="AIQA project backend is built with Python and FastAPI.",
            normalized_content="aiqa project backend python fastapi",
            importance=0.8,
            source=MemorySource.USER_EXPLICIT,
        )
    )
    await service.remember(
        MemoryCandidate(
            category=MemoryCategory.FACT,
            content="User location is Delhi.",
            normalized_content="user location delhi",
            importance=0.5,
            source=MemorySource.USER_EXPLICIT,
        )
    )

    # Search for "browser"
    browser_results = await service.search(query="browser")
    assert len(browser_results) >= 1
    assert "Chrome" in browser_results[0].content

    # Search for "AIQA Python"
    aiqa_results = await service.search(query="AIQA Python")
    assert len(aiqa_results) >= 1
    assert "FastAPI" in aiqa_results[0].content


# ==========================================
# 8. Expiration Cleanup
# ==========================================


@pytest.mark.asyncio
async def test_memory_expiration(db_session):
    """Expired temporary memories are deactivated during cleanup."""
    service = MemoryService(db_session)

    # Temporary memory expiring in the past
    past_time = datetime.now(UTC) - timedelta(hours=1)
    cand = MemoryCandidate(
        category=MemoryCategory.WORKFLOW,
        content="Use Edge for temporary test run.",
        normalized_content="use edge temporary test run",
        expires_at=past_time,
    )
    rec, _ = await service.remember(cand)
    assert rec.status == "ACTIVE"

    # Run cleanup
    cleaned = await service.cleanup_expired()
    assert cleaned >= 1

    expired_rec = await service.get(rec.id)
    assert expired_rec.status == "EXPIRED"


# ==========================================
# 9. Forget / Soft Delete
# ==========================================


@pytest.mark.asyncio
async def test_memory_forget(db_session):
    """forget() sets status to FORGOTTEN and removes from active queries."""
    service = MemoryService(db_session)

    cand = MemoryCandidate(
        category=MemoryCategory.PREFERENCE,
        content="User prefers Hindi.",
        normalized_content="user prefers hindi",
    )
    rec, _ = await service.remember(cand)

    # Forget
    forgotten = await service.forget(rec.id)
    assert forgotten is True

    # Active listing is empty
    active_mems = await service.list_memories(status="ACTIVE")
    assert len(active_mems) == 0

    # Record still exists as FORGOTTEN
    forgotten_rec = await service.get(rec.id)
    assert forgotten_rec.status == "FORGOTTEN"


# ==========================================
# 10. Security: Sensitive Data Rejection
# ==========================================


def test_sensitive_credential_rejection():
    """API keys, passwords, and secret tokens are rejected unconditionally."""
    sensitive_samples = [
        "Remember my api key is mj_live_t0G6e8tMBuTHurw1iMxkw0kD41w01E29NZbUrR6j0gk",
        "Password: mySuperSecretPassword123",
        "Authorization: Bearer ya29.a0AfH6SMCxyz1234567890abcdefghijklmnopqrstuvwxyz",
        "sk-proj-abcdef1234567890abcdef1234567890",
        "AIzaSyD-1234567890abcdefghijklmnopqrstuvwxyz",
        "oauth_token = ya29.abcdef1234567890",
    ]

    for sample in sensitive_samples:
        assert contains_sensitive_data(sample) is True
        cand = MemoryCandidate(
            category=MemoryCategory.FACT,
            content=sample,
            normalized_content=sample.lower(),
        )
        is_allowed, reason = evaluate_memory_policy(cand)
        assert not is_allowed
        assert reason == "REJECTED_SENSITIVE_CREDENTIALS"


# ==========================================
# 11. MemoryManager & AI Context Retrieval
# ==========================================


@pytest.mark.asyncio
async def test_memory_manager_process_and_context(db_session):
    """MemoryManager processes explicit prompt and prepares AI reasoning context."""
    manager = MemoryManager()

    # 1. Process explicit user statement
    rec, status = await manager.process_explicit_memory(
        text="Remember that I prefer Hinglish",
        db=db_session,
    )
    assert status == "STORED"
    assert rec is not None

    # 2. Retrieve AI reasoning context
    context_mems = await manager.get_memory_context(
        query="What language does user prefer?",
        db=db_session,
        limit=3,
    )
    assert len(context_mems) >= 1
    assert "Hinglish" in context_mems[0]["content"]
    assert context_mems[0]["category"] == "PREFERENCE"


# ==========================================
# 12. Explicit "remember ..." Requests, And Sentences That Are Not One
# ==========================================


@pytest.mark.parametrize(
    ("text", "expected_content"),
    [
        ("Remember this: mera naam Abhishek hai", "mera naam Abhishek hai"),
        ("remember this, my dog's name is Bruno", "my dog's name is Bruno"),
        ("Please remember that my dog's name is Bruno", "my dog's name is Bruno"),
        ("MJ, remember this my locker code is 4321", "my locker code is 4321"),
        ("Can you remember that my sister's birthday is in May", "my sister's birthday is in May"),
        ("Remember my dog's name is Bruno", "my dog's name is Bruno"),
        ("yaad rakho ki mera flight kal subah 6 baje hai", "mera flight kal subah 6 baje hai"),
        ("Yaad rakhna: meri gadi ka number DL01AB1234 hai", "meri gadi ka number DL01AB1234 hai"),
        ("ye yaad rakho mujhe subah 6 baje uthna hai", "mujhe subah 6 baje uthna hai"),
        ("Note that the meeting is at 5pm", "the meeting is at 5pm"),
    ],
)
def test_a_remember_request_keeps_the_fact_without_the_request(text, expected_content):
    """'remember this: ...' and 'yaad rakho ...' used to leave the cue in the fact, or not count at all."""
    candidate = MemoryExtractor().extract_candidate(text)

    assert candidate is not None
    assert candidate.category == MemoryCategory.FACT
    assert candidate.content == expected_content


@pytest.mark.parametrize(
    "text",
    ["Remember this", "Remember this.", "Please remember this!", "remember", "yaad rakho", "Yaad rakhna ki"],
)
def test_a_remember_request_with_nothing_after_it_keeps_nothing(text):
    """A bare 'remember this.' used to be stored as the fact 'this.'."""
    assert MemoryExtractor().extract_candidate(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "mujhe notepad kholna hai",
        "mujhe chai pasand hai",
        "mujhe volume kam karna hai",
        "I prefer tea",
        "mera primary browser kya hai",
        "kya mera primary browser Chrome hai?",
        "what is my primary browser?",
        "remember what I told you yesterday?",
        "do you remember my name",
        "Aaj mausam kaisa hai",
    ],
)
def test_ordinary_sentences_and_questions_are_not_taken_for_memories(text):
    """Every message goes through the extractor: 'mujhe <word>' used to become 'User prefers <word>.' (and
    replace the real language preference), and a question about the browser used to become a new browser."""
    assert MemoryExtractor().extract_candidate(text) is None


@pytest.mark.parametrize(
    "text",
    ["mujhe Hindi mein baat karna pasand hai", "I prefer English", "Remember that I prefer Hinglish"],
)
def test_a_stated_language_preference_is_still_understood(text):
    candidate = MemoryExtractor().extract_candidate(text)

    assert candidate is not None
    assert candidate.subject_key == "preferred_language"


def test_favourite_and_primary_browser_share_one_slot_so_the_newer_one_replaces_the_older():
    extractor = MemoryExtractor()

    first = extractor.extract_candidate("Remember that mera favourite browser Chrome hai")
    later = extractor.extract_candidate("ab mera favourite browser Edge hai")

    assert first is not None
    assert later is not None
    assert first.subject_key == later.subject_key == "preferred_browser"
    assert "Chrome" in first.content
    assert "Edge" in later.content


def test_a_remember_request_cannot_be_used_to_keep_a_credential():
    candidate = MemoryExtractor().extract_candidate("Remember this: my password: hunter2xyz")

    assert candidate is not None
    is_allowed, reason = evaluate_memory_policy(candidate)
    assert not is_allowed
    assert reason == "REJECTED_SENSITIVE_CREDENTIALS"


@pytest.mark.asyncio
async def test_a_bare_remember_stores_nothing_and_says_so(db_session):
    record, status = await MemoryManager().process_explicit_memory(text="Remember this.", db=db_session)

    assert record is None
    assert status == "NO_MEMORY_INTENT"
    assert await MemoryService(db_session).list_memories() == []


# ==========================================
# 13. A Request On Its Own, A Request At The End, And Devanagari
# ==========================================


@pytest.mark.parametrize(
    "request_text",
    ["Remember this", "yaad rakhna", "Isko yaad rakho.", "Please remember that", "याद रखना", "इसको याद रखो"],
)
def test_a_request_with_nothing_else_in_it_keeps_what_was_said_just_before(request_text):
    """'Mera naam Abhishek hai' and then, separately, 'yaad rakhna' used to keep nothing at all."""
    candidate = MemoryExtractor().extract_candidate(request_text, previous_text="Mera naam Abhishek hai")

    assert candidate is not None
    assert candidate.category == MemoryCategory.FACT
    assert candidate.content == "Mera naam Abhishek hai"


@pytest.mark.parametrize("previous", ["", "yaad rakhna", "Kya tum meri madad kar sakte ho?", "ok"])
def test_a_request_on_its_own_keeps_nothing_when_what_came_before_is_not_a_statement(previous):
    assert MemoryExtractor().extract_candidate("Remember this", previous_text=previous) is None


@pytest.mark.parametrize(
    ("text", "expected_content"),
    [
        ("Mera naam Abhishek hai, yaad rakhna", "Mera naam Abhishek hai"),
        ("Mera naam Abhishek hai. Isko yaad rakhna.", "Mera naam Abhishek hai"),
        ("mera naam Abhishek hai yaad rakhna", "mera naam Abhishek hai"),
        ("My name is Abhishek, remember this", "My name is Abhishek"),
        ("मेरा नाम अभिषेक है, याद रखना", "मेरा नाम अभिषेक है"),
    ],
)
def test_a_request_at_the_end_keeps_what_came_before_it(text, expected_content):
    candidate = MemoryExtractor().extract_candidate(text)

    assert candidate is not None
    assert candidate.content == expected_content


@pytest.mark.parametrize(
    ("text", "expected_content"),
    [
        ("remember kar lo ki mera naam Abhishek hai", "mera naam Abhishek hai"),
        ("Mera naam Abhishek hai, isko remember kar lo", "Mera naam Abhishek hai"),
    ],
)
def test_remember_kar_lo_is_a_request_too(text, expected_content):
    candidate = MemoryExtractor().extract_candidate(text)

    assert candidate is not None
    assert candidate.content == expected_content


@pytest.mark.parametrize(
    "text",
    ["kal yaad rakhna", "I can't remember it", "do you remember this", "Kya tum yaad rakhoge"],
)
def test_words_that_only_look_like_a_request_at_the_end_keep_nothing(text):
    assert MemoryExtractor().extract_candidate(text) is None


def test_a_devanagari_request_keeps_the_fact_after_it_with_its_vowel_signs():
    candidate = MemoryExtractor().extract_candidate("याद रखना कि मेरा नाम अभिषेक है")

    assert candidate is not None
    assert candidate.content == "मेरा नाम अभिषेक है"
    assert candidate.normalized_content == "मेरा नाम अभिषेक है"  # the vowel signs are not \w, and must survive


def test_a_devanagari_name_that_starts_like_a_question_word_is_still_a_fact():
    candidate = MemoryExtractor().extract_candidate("याद रखना कि कबीर मेरे दोस्त हैं")

    assert candidate is not None
    assert candidate.content == "कबीर मेरे दोस्त हैं"


def test_the_previous_user_message_is_the_one_before_the_latest_and_never_an_assistant_reply():
    history = [
        SimpleNamespace(role="user", content="Mera naam Abhishek hai"),
        SimpleNamespace(role="assistant", content="Nice to meet you"),
        SimpleNamespace(role="user", content="yaad rakhna"),
    ]

    assert previous_user_message(history) == "Mera naam Abhishek hai"
    assert previous_user_message(history[-1:]) is None
    assert previous_user_message([]) is None


@pytest.mark.asyncio
async def test_a_request_on_its_own_stores_what_the_user_said_before_it(db_session):
    record, status = await MemoryManager().process_explicit_memory(
        text="Yaad rakhna", db=db_session, previous_text="Mera naam Abhishek hai"
    )

    assert status == "STORED"
    assert record is not None
    assert record.content == "Mera naam Abhishek hai"
