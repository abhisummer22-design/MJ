"""`clear chat` clears chat, and only chat.

Three separate stores with three separate lifetimes:

* conversation messages - what `clear chat` deletes;
* long-term memories - things MJ was told to keep;
* the document index - files the user pointed MJ at.

They are easy to conflate and the confusion would be expensive in both directions. If clearing the chat
also dropped the document index, a user who cleared their history to tidy up would silently lose their
index and have to re-run the index command. If it failed to clear the messages, "clear chat" would be a
lie. So the requirement is tested as behaviour on all three at once, through the real
`clear_session_messages` that the real `system.clear_chat` tool calls.
"""

from __future__ import annotations

import pytest
import pytest_asyncio

from mj.core.config import Settings
from mj.documents.ingest import DocumentIndexService
from mj.documents.retrieval import DocumentRetriever
from mj.documents.turn import run_turn_documents
from mj.memory.manager import MemoryManager
from mj.persistence.database import DatabaseManager
from mj.persistence.repositories.document_repository import DocumentRepository
from mj.persistence.service import PersistenceService

EXTENSIONS = frozenset({".md", ".txt"})
QUERY = "what is the wifi password"


@pytest.fixture(autouse=True)
def stub_model(monkeypatch):
    import mj.documents.ingest as ingest_module
    import mj.documents.retrieval as retrieval_module

    class Stub:
        def embed(self, text: str) -> list[float] | None:
            if not text or not text.strip():
                return None
            joined = text.lower()
            return [1.0 if topic in joined else 0.0 for topic in ("wifi", "password", "router", "recipe")]

        def embed_many(self, texts):
            return [self.embed(text) for text in texts]

    monkeypatch.setattr(ingest_module, "get_embedding_service", Stub)
    monkeypatch.setattr(retrieval_module, "get_embedding_service", Stub)


@pytest_asyncio.fixture
async def manager():
    instance = DatabaseManager(database_url="sqlite+aiosqlite:///:memory:")
    await instance.init_db()
    yield instance
    await instance.close()


def rag_settings(tmp_path) -> Settings:
    return Settings(
        APP_ENV="test",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        DOCUMENT_ROOTS=str(tmp_path),
    )


@pytest.mark.asyncio
async def test_clearing_the_chat_leaves_the_document_index_and_memories_alone(manager, tmp_path):
    """Index a document, use it, clear the chat, use it again. Retrieval must be unaffected."""
    root = tmp_path / "notes"
    root.mkdir()
    (root / "network.md").write_bytes(
        b"# Network\n\nThe wifi password is written on the sticker under the router.\n"
    )

    # 1. A document is indexed, and the folder is what MJ would search.
    async with manager.session() as db:
        report = await DocumentIndexService(db).index_paths([root], extensions=EXTENSIONS)
    assert report.files_indexed == 1

    # 2. A conversation happens, and a memory is stored alongside it.
    async with manager.session() as db:
        service = PersistenceService(db)
        conversation = await service.resolve_active_conversation(session_id="session-1")
        for role, text in (("user", QUERY), ("assistant", "It is on the sticker."), ("user", "thanks")):
            await service.append_message(conversation_id=conversation.id, role=role, content=text)
        await MemoryManager().process_explicit_memory(
            text="remember that my wifi network is called MJ-Home",
            db=db,
        )
    async with manager.session() as db:
        from mj.memory.service import MemoryService

        assert len(await MemoryService(db).list_memories()) == 1

    # 3. Retrieval works.
    async with manager.session() as db:
        before, items = await run_turn_documents(text=QUERY, db=db, settings=rag_settings(tmp_path))
    assert before.status == "DOCUMENTS_FOUND"
    assert items and "sticker" in items[0]["content"]

    # 4. `clear chat` - the real function the real tool calls.
    async with manager.session() as db:
        deleted = await PersistenceService(db).clear_session_messages(session_id="session-1")
    assert deleted == 3

    # 5. The messages are gone, and only the messages are gone.
    async with manager.session() as db:
        remaining = await PersistenceService(db).get_recent_conversation_history(
            conversation_id=conversation.id, limit=50
        )
        assert remaining == []

        from mj.memory.service import MemoryService

        memories = await MemoryService(db).list_memories()
        assert len(memories) == 1, "clear chat must not forget what the user asked MJ to keep"

        repo = DocumentRepository(db)
        assert await repo.count_files() == 1, "clear chat must not delete the RAG index"
        assert await repo.count_chunks() == 1, "clear chat must not delete RAG chunks"

    # 6. And retrieval still works, with the same passage.
    async with manager.session() as db:
        after, again = await run_turn_documents(text=QUERY, db=db, settings=rag_settings(tmp_path))
        passages = await DocumentRetriever(db, root_paths=None).retrieve(QUERY, min_similarity=0.30)

    assert after.status == before.status
    assert again == items, "the retrieved passages must be identical after clearing the chat"
    assert passages and "sticker" in passages[0].content


@pytest.mark.asyncio
async def test_clearing_one_session_does_not_touch_another_sessions_documents(manager, tmp_path):
    root = tmp_path / "notes"
    root.mkdir()
    (root / "a.md").write_bytes(b"wifi password on the router sticker\n")

    async with manager.session() as db:
        await DocumentIndexService(db).index_paths([root], extensions=EXTENSIONS)
        service = PersistenceService(db)
        first = await service.resolve_active_conversation(session_id="session-a")
        await service.append_message(conversation_id=first.id, role="user", content="hello")

    async with manager.session() as db:
        await PersistenceService(db).clear_session_messages(session_id="session-a")

    async with manager.session() as db:
        assert await DocumentRepository(db).count_chunks() == 1


def test_clear_chat_cannot_name_the_document_tables():
    """Structural, and the reason the behavioural test above is not just reassurance.

    `clear_session_messages` deletes `Message` rows and nothing else. There is no path from it to
    `document_chunks` or `indexed_files`, so a future change to the document index cannot accidentally
    become reachable from "clear my chat history".
    """
    import inspect

    from mj.persistence.repositories.message_repository import MessageRepository
    from mj.persistence.service import PersistenceService

    source = inspect.getsource(PersistenceService.clear_session_messages)
    assert "document" not in source.lower()
    assert "chunk" not in source.lower()
    assert "indexed_file" not in source.lower()

    message_source = inspect.getsource(MessageRepository.delete_by_conversation)
    for word in ("document_chunk", "indexed_file", "memor"):
        assert word not in message_source.lower()


def test_the_clear_chat_tool_only_calls_clear_session_messages():
    """The tool is the other half of the chain: whatever it does, this is what it reaches."""
    import inspect

    from mj.tools.system.clear_chat import ClearChatTool

    source = inspect.getsource(ClearChatTool.execute)
    assert "clear_session_messages" in source
    for word in ("document", "chunk", "indexed_file"):
        assert word not in source.lower()