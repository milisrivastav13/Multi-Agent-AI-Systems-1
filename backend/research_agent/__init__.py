"""
Research Agent package.

Phase 1 public API:
    run_research_query(query, document_id=None, retriever=None) -> ResearchResult
"""

from .agent import run_research_query
from .synthesiser import synthesise_answer
from .retriever import build_retriever
from .models import (
    ResearchResult,
    RetrievedChunk,
    SubQuestion,
    SubQuestionResult,
)

__all__ = [
    "run_research_query",
    "synthesise_answer",
    "build_retriever",
    "ResearchResult",
    "RetrievedChunk",
    "SubQuestion",
    "SubQuestionResult",
]
