"""
Research Agent – Phase 1: query handling and orchestration.

Public API:
    run_research_query(query, document_id=None, retriever=None) -> ResearchResult

Phase 1 delivers:
    - Query normalisation and validation.
    - Multi-part question detection and splitting.
    - Per-sub-question orchestration loop with an optional retriever hook.

Phase 2 (retrieval integration) requires only:
    - Passing a concrete retriever callable to run_research_query().
    - The orchestrator calls retriever(sub_question_text, document_id) and
      expects a list[RetrievedChunk].

This module never imports FastAPI or the database layer directly.
"""

from __future__ import annotations

import logging
import re
from typing import Callable, List, Optional

from .models import (
    ResearchResult,
    RetrievedChunk,
    SubQuestion,
    SubQuestionResult,
)
from .synthesiser import synthesise_answer

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Hard ceiling on sub-questions per query to prevent runaway splitting.
MAX_SUB_QUESTIONS = 8

# Conjunctions and punctuation that signal a compound question.
_SPLIT_PATTERN = re.compile(
    r"""
        (?:
            [.?!]+          # sentence-terminal punctuation
            |
            [;]             # semicolons between clauses
            |
            \band\b       # "and" as a logical separator
            |
            ,\s*and\b     # ", and ..."
            |
            \balso\b      # "also" as an additive connector
            |
            \badditionally\b
            |
            \bfurthermore\b
            |
            \bmoreover\b
            |
            \bin\s+addition\b
        )
    """,
    re.VERBOSE | re.IGNORECASE,
)

# A string is only treated as a question if it has a subject-verb structure.
# Minimum threshold: at least 4 words.
_MIN_QUESTION_WORDS = 4


# ---------------------------------------------------------------------------
# Step 1: Query normalisation
# ---------------------------------------------------------------------------

def _normalise_query(raw: str) -> str:
    """Strip, collapse whitespace, and ensure sentence-terminal punctuation."""
    q = raw.strip()
    q = re.sub(r"\s+", " ", q)
    if q and q[-1] not in ".?!":
        q += "?"
    return q


# ---------------------------------------------------------------------------
# Step 2: Multi-part detection and splitting
# ---------------------------------------------------------------------------

def _is_multi_part(query: str) -> bool:
    """Return True when the query contains more than one question signal."""
    # Count question marks + sentence boundaries (excluding trailing one)
    marks = len(re.findall(r"[?]", query))
    if marks > 1:
        return True
    # Count explicit conjunctive connectors
    connectors = len(re.findall(
        r"\b(?:and|also|additionally|furthermore|moreover|in\s+addition)\b",
        query, re.IGNORECASE
    ))
    return connectors >= 1


def _split_into_sub_questions(query: str) -> List[SubQuestion]:
    """Split a compound query into atomic sub-questions.

    Returns a list of SubQuestion objects.  If the query is atomic, returns
    a single-element list containing the whole query.
    """
    if not _is_multi_part(query):
        return [SubQuestion(text=query.strip("?").strip() + "?", index=0)]

    # Split on the pattern defined above.
    parts = _SPLIT_PATTERN.split(query)

    sub_questions: List[SubQuestion] = []
    for raw in parts:
        text = raw.strip()
        # Discard fragments that are too short to be meaningful.
        if not text or len(text.split()) < _MIN_QUESTION_WORDS:
            continue
        # Ensure each sub-question ends with a question mark.
        if not text.endswith("?"):
            text += "?"
        sub_questions.append(
            SubQuestion(text=text, index=len(sub_questions))
        )

    # Fallback: if splitting produced nothing useful, treat as atomic.
    if not sub_questions:
        return [SubQuestion(text=query.strip("?").strip() + "?", index=0)]

    # Enforce ceiling.
    if len(sub_questions) > MAX_SUB_QUESTIONS:
        logger.warning(
            "Query split into %d sub-questions; truncating to %d.",
            len(sub_questions), MAX_SUB_QUESTIONS,
        )
        sub_questions = sub_questions[:MAX_SUB_QUESTIONS]

    return sub_questions


# ---------------------------------------------------------------------------
# Step 3: Per-sub-question orchestration
# ---------------------------------------------------------------------------

# Retriever type alias: (question_text, document_id) -> list[RetrievedChunk]
RetrieverFn = Callable[[str, Optional[str]], List[RetrievedChunk]]


def _process_sub_question(
    sq: SubQuestion,
    document_id: Optional[str],
    retriever: Optional[RetrieverFn],
) -> SubQuestionResult:
    """Orchestrate retrieval for one sub-question.

    Phase 1: if no retriever is supplied, return an empty result.
    Phase 2: a concrete retriever will populate chunks; synthesis happens here.
    """
    result = SubQuestionResult(sub_question=sq)

    if retriever is None:
        # Phase 1 – retrieval not yet wired.
        logger.debug(
            "[research] sub-question %d: no retriever (Phase 1) — %r",
            sq.index, sq.text,
        )
        return result

    # Phase 2 hook: call the retriever and attach chunks.
    try:
        chunks = retriever(sq.text, document_id)
        result.chunks = chunks if isinstance(chunks, list) else []
        logger.debug(
            "[research] sub-question %d: retrieved %d chunk(s)",
            sq.index, len(result.chunks),
        )
    except Exception as exc:
        logger.warning(
            "[research] retrieval failed for sub-question %d: %s",
            sq.index, exc,
        )

    return result


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def run_research_query(
    query: str,
    document_id: Optional[str] = None,
    retriever: Optional[RetrieverFn] = None,
) -> ResearchResult:
    """Process a user research query end-to-end.

    Args:
        query:       Raw user question (may be compound).
        document_id: Restrict retrieval to one document, or None for all.
        retriever:   Optional callable (question, document_id) -> chunks.
                     None in Phase 1; wired to search_documents in Phase 2.

    Returns:
        ResearchResult with sub-questions and per-sub-question results.
        final_answer is None until Phase 2 synthesis is implemented.
    """
    logger.info("[research] Query received: %r", query)

    errors: List[str] = []

    # Validate.
    if not isinstance(query, str) or not query.strip():
        return ResearchResult(
            original_query=query,
            errors=["Query must be a non-empty string."],
        )

    # Normalise.
    normalised = _normalise_query(query)
    logger.debug("[research] Normalised: %r", normalised)

    # Split.
    sub_questions = _split_into_sub_questions(normalised)
    logger.info(
        "[research] Split into %d sub-question(s): %s",
        len(sub_questions),
        [sq.text for sq in sub_questions],
    )

    # Orchestrate.
    sub_results: List[SubQuestionResult] = []
    for sq in sub_questions:
        sr = _process_sub_question(sq, document_id, retriever)
        sub_results.append(sr)

    result = ResearchResult(
        original_query=query,
        sub_questions=sub_questions,
        sub_results=sub_results,
        final_answer=None,
        document_id=document_id,
        errors=errors,
    )

    # Phase 3: synthesise per-sub-question answers and final_answer
    # from retrieved chunks.  No LLM required; never invents facts.
    result = synthesise_answer(result)

    logger.info(
        "[research] Done. sub_questions=%d errors=%d",
        len(sub_questions), len(errors),
    )
    return result
