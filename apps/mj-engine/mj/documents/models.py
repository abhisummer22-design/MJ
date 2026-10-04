"""Value objects shared by the document index and retrieval paths."""

from __future__ import annotations

from typing import Any


class DocumentSearchOutcome:
    """Why the document half of a turn did or did not contribute, so it can be logged and reported."""

    __slots__ = ("chars", "error", "passages", "status")

    def __init__(self, status: str, passages: list[dict[str, Any]] | None = None, error: str | None = None) -> None:
        self.status = status
        self.passages: list[dict[str, Any]] = passages or []
        self.chars = sum(len(str(item.get("content") or "")) for item in self.passages)
        self.error = error

    @property
    def failed(self) -> bool:
        return self.status == "DOCUMENT_RETRIEVAL_FAILED"

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<DocumentSearchOutcome({self.status}, passages={len(self.passages)}, chars={self.chars})>"