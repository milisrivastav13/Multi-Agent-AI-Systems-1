"""
Research Agent – Phase 2: retrieval integration.

Provides build_retriever(), which wraps search_documents() from the
Document Agent pipeline into the RetrieverFn interface expected by
run_research_query().

SearchResult (from backend.document_agent.models) has three fields:
    text:     str
    metadata: dict   -- contains document_id, page_number, file_type, etc.
    score:    Optional[float]

The mapping to RetrievedChunk preserves document_id and page_number from
metadata, plus the raw metadata dict for Phase 3 citation use.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from backend.document_agent.pipeline import search_documents
from backend.document_agent.exceptions import DocumentAgentError

from .models import RetrievedChunk

logger = logging.getLogger(__name__)


def _map_search_result(sr) -> RetrievedChunk:
    """Map one SearchResult to a RetrievedChunk.

    Extracts document_id and page_number from the metadata dict.
    All other metadata is preserved in the raw_metadata field for
    downstream use (e.g. citations in Phase 3).
    """
    meta: dict = sr.metadata if isinstance(sr.metadata, dict) else {}
    return RetrievedChunk(
        text=sr.text,
        document_id=meta.get("document_id", ""),
        score=sr.score,
        page_number=meta.get("page_number"),
        raw_metadata=meta,
    )


def build_retriever(top_k: int = 5):
    """Return a RetrieverFn that calls search_documents().

    Args:
        top_k: Maximum number of chunks to retrieve per sub-question.

    Returns:
        A callable with signature (question: str, document_id: Optional[str])
        -> List[RetrievedChunk], ready to pass to run_research_query().
    """
    def retriever(question: str, document_id: Optional[str]) -> List[RetrievedChunk]:
        """Retrieve relevant chunks for one question.

        Returns an empty list (never raises) on empty results or retrieval
        errors, so the orchestrator can continue with the remaining
        sub-questions.
        """
        if not question or not question.strip():
            return []

        try:
            results = search_documents(
                query=question,
                top_k=top_k,
                document_id=document_id,
            )
        except DocumentAgentError as exc:
            logger.warning("[research/retriever] DocumentAgentError: %s", exc)
            return []
        except Exception as exc:
            logger.warning("[research/retriever] Unexpected error: %s", exc)
            return []

        if not results:
            return []

        chunks = [_map_search_result(sr) for sr in results]
        logger.debug(
            "[research/retriever] question=%r doc=%r -> %d chunk(s)",
            question, document_id, len(chunks),
        )
        return chunks

    return retriever
