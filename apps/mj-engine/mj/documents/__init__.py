"""Retrieval-augmented context from the user's own files on disk.

Phase 1 is local files and folders only: MJ reads plain-text documents the user points it at, cuts
them into passages, and can quote a relevant passage back in a turn. There is no PDF or DOCX parsing,
no web corpus, no vector database and no second embedding model - the local ONNX model in
`mj.memory.embeddings` is the one that embeds everything here.

Read in this order:

* `mj.documents.reader`     - encodings a Windows machine actually produces, and the root boundary
* `mj.documents.chunking`   - line-preserving, deterministic passage boundaries
* `mj.documents.ingest`     - idempotent indexing; one bad file does not end the run
* `mj.documents.retrieval`  - ranking, the similarity floor, and overlap suppression
* `mj.documents.prompt`     - the delimiters and why untrusted file bytes stay out of the system prompt
* `mj.documents.turn`       - the request-path helper, which can never cost a turn its reply
"""

from mj.documents.chunking import TextChunk, chunk_text, covers_document
from mj.documents.ingest import DocumentIndexService, IndexReport, document_id_for
from mj.documents.models import DocumentSearchOutcome
from mj.documents.prompt import REFERENCE_BEGIN, REFERENCE_END, neutralise_delimiters, render_passages
from mj.documents.reader import DecodedText, decode_bytes, is_within_roots, resolve_roots, walk_root
from mj.documents.retrieval import DocumentRetriever, RetrievedPassage

__all__ = [
    "REFERENCE_BEGIN",
    "REFERENCE_END",
    "DecodedText",
    "DocumentIndexService",
    "DocumentRetriever",
    "DocumentSearchOutcome",
    "IndexReport",
    "RetrievedPassage",
    "TextChunk",
    "chunk_text",
    "covers_document",
    "decode_bytes",
    "document_id_for",
    "is_within_roots",
    "neutralise_delimiters",
    "render_passages",
    "resolve_roots",
    "walk_root",
]