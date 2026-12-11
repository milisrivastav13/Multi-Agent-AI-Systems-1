
"""
Research Agent: query handling and research orchestration.

Public API:
    run_research_query(query, document_id=None, retriever=None)

Responsibilities:
    - Query normalisation and validation.
    - Conservative multi-part question detection and splitting.
    - Per-question retrieval orchestration.
    - Evidence-based answer synthesis.

This module does not directly depend on FastAPI or the database layer.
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

MAX_SUB_QUESTIONS = 5
_MIN_QUESTION_WORDS = 3

# Split only on explicit question marks and semicolons.
# Do not split on ordinary sentence boundaries: numbered instructions,
# formatting requirements, and evidence constraints must stay together.
_SPLIT_PATTERN = re.compile(r"[?;]+")


def _normalise_query(raw: str) -> str:
    """Trim the query and collapse whitespace without changing its meaning."""
    query = raw.strip()
    query = re.sub(r"\s+", " ", query)

    if query and query[-1] not in ".?!":
        query += "?"

    return query


def _is_multi_part(query: str) -> bool:
    """
    Detect explicit multiple-question boundaries.

    Ordinary full stops are intentionally ignored because they frequently
    occur in numbered prompts and answer-formatting instructions.
    """
    question_parts = [
        part.strip()
        for part in _SPLIT_PATTERN.split(query)
        if part.strip()
    ]

    return len(question_parts) > 1


def _split_into_sub_questions(query: str) -> List[SubQuestion]:
    """
    Split only explicit questions or semicolon-separated requests.

    Numbered lists and instruction sentences remain attached to their
    original query instead of becoming unrelated retrieval searches.
    """
    if not _is_multi_part(query):
        text = query.strip().rstrip(" .?!;").strip()
        return [SubQuestion(text=text + "?", index=0)]

    parts = _SPLIT_PATTERN.split(query)
    sub_questions: List[SubQuestion] = []

    for raw in parts:
        text = raw.strip().rstrip(" .?!;").strip()

        if not text or len(text.split()) < _MIN_QUESTION_WORDS:
            continue

        sub_questions.append(
            SubQuestion(
                text=text + "?",
                index=len(sub_questions),
            )
        )

    if not sub_questions:
        text = query.strip().rstrip(" .?!;").strip()
        return [SubQuestion(text=text + "?", index=0)]

    if len(sub_questions) > MAX_SUB_QUESTIONS:
        logger.warning(
            "[research] Query split into %d parts; limiting to %d.",
            len(sub_questions),
            MAX_SUB_QUESTIONS,
        )
        sub_questions = sub_questions[:MAX_SUB_QUESTIONS]

    return sub_questions


# Retriever signature:
# retriever(question_text, document_id) -> list[RetrievedChunk]
RetrieverFn = Callable[[str, Optional[str]], List[RetrievedChunk]]


def _process_sub_question(
    sq: SubQuestion,
    document_id: Optional[str],
    retriever: Optional[RetrieverFn],
) -> SubQuestionResult:
    """Retrieve evidence for one sub-question."""
    result = SubQuestionResult(sub_question=sq)

    if retriever is None:
        logger.debug(
            "[research] No retriever configured for sub-question %d: %r",
            sq.index,
            sq.text,
        )
        return result

    try:
        chunks = retriever(sq.text, document_id)
        result.chunks = chunks if isinstance(chunks, list) else []

        logger.debug(
            "[research] Sub-question %d retrieved %d chunks.",
            sq.index,
            len(result.chunks),
        )

    except Exception:
        logger.exception(
            "[research] Retrieval failed for sub-question %d.",
            sq.index,
        )

    return result


def run_research_query(
    query: str,
    document_id: Optional[str] = None,
    retriever: Optional[RetrieverFn] = None,
) -> ResearchResult:
    """Run query normalisation, splitting, retrieval and synthesis."""
    logger.info("[research] Query received: %r", query)

    errors: List[str] = []

    if not isinstance(query, str) or not query.strip():
        return ResearchResult(
            original_query=query,
            errors=["Query must be a non-empty string."],
        )

    normalised = _normalise_query(query)
    logger.debug("[research] Normalised query: %r", normalised)

    sub_questions = _split_into_sub_questions(normalised)

    logger.info(
        "[research] Split into %d sub-question(s): %s",
        len(sub_questions),
        [sq.text for sq in sub_questions],
    )

    sub_results: List[SubQuestionResult] = []

    for sq in sub_questions:
        sub_results.append(
            _process_sub_question(sq, document_id, retriever)
        )

    result = ResearchResult(
        original_query=query,
        sub_questions=sub_questions,
        sub_results=sub_results,
        final_answer=None,
        document_id=document_id,
        errors=errors,
    )

    result = synthesise_answer(result)

    logger.info(
        "[research] Completed. sub_questions=%d errors=%d",
        len(sub_questions),
        len(errors),
    )

    return result
