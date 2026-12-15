
"""
Research Agent retrieval integration.

Uses targeted financial and qualitative query expansion.
Search results are interleaved so one query cannot crowd out
the evidence returned by other query variants.

This module is read-only: it does not modify or re-index stored data.
"""

from __future__ import annotations

import logging
import re
from typing import List, Optional

import backend.document_agent.pipeline as document_pipeline

from backend.document_agent.exceptions import DocumentAgentError
from .models import RetrievedChunk

logger = logging.getLogger(__name__)

_WHITESPACE_RE = re.compile(r"\s+")

_FINANCIAL_QUERY_RE = re.compile(
    r"\b(revenue|sales|income|profit|loss|expense|expenditure|"
    r"assets|liabilities|cash flow|ebitda|tax|debt|equity|margin|financial)\b",
    re.IGNORECASE,
)

_ASSETS_QUERY_RE = re.compile(r"\b(total\s+assets?|assets?)\b", re.I)
_REVENUE_QUERY_RE = re.compile(r"\b(revenue|revenues|sales|net\s+sales)\b", re.I)
_PROFIT_QUERY_RE = re.compile(r"\b(net\s+profit|profit|net\s+income|income)\b", re.I)

_RISK_QUERY_RE = re.compile(r"\b(risk|risks|threat|challenge|uncertaint)\w*\b", re.I)
_STRATEGY_QUERY_RE = re.compile(r"\b(strateg\w*|growth|priorit\w*|expansion)\b", re.I)

_CONTEXT_RADIUS = 3


def _normalise_text(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", (text or "").lower()).strip()


def _map_search_result(sr) -> RetrievedChunk:
    meta = sr.metadata if isinstance(sr.metadata, dict) else {}

    return RetrievedChunk(
        text=sr.text or "",
        document_id=meta.get("document_id", ""),
        score=sr.score,
        page_number=meta.get("page_number"),
        raw_metadata=meta,
    )


def _is_financial_query(question: str) -> bool:
    return bool(_FINANCIAL_QUERY_RE.search(question or ""))


def _financial_query_variants(question: str) -> List[str]:
    variants = []

    if _ASSETS_QUERY_RE.search(question):
        variants.extend([
            "consolidated balance sheets total assets",
            "consolidated balance sheet total assets current assets liabilities",
            "consolidated statement of financial position total assets",
            "total assets fiscal year balance sheet comparative years",
        ])

    if _REVENUE_QUERY_RE.search(question):
        variants.extend([
            "consolidated statements of income total revenues net sales",
            "consolidated statement of operations total revenue",
            "net sales membership and other income total revenues",
            "consolidated revenue sales income statement",
        ])

    if _PROFIT_QUERY_RE.search(question):
        variants.extend([
            "consolidated statements of income net income net profit",
            "consolidated net income attributable to shareholders",
            "consolidated profit after tax statement",
        ])

    unique = []
    seen = {_normalise_text(question)}

    for variant in variants:
        key = _normalise_text(variant)
        if key and key not in seen:
            seen.add(key)
            unique.append(variant)

    return unique[:4]


def _qualitative_query_variants(question: str) -> List[str]:
    variants = []

    if _RISK_QUERY_RE.search(question):
        variants.extend([
            "annual report risk factors principal risks uncertainties",
            "business risks cybersecurity competition supply chain regulatory risks",
        ])

    if _STRATEGY_QUERY_RE.search(question):
        variants.extend([
            "company strategy strategic priorities growth investments",
            "business strategy customer experience technology expansion innovation",
        ])

    unique = []
    seen = {_normalise_text(question)}

    for variant in variants:
        key = _normalise_text(variant)
        if key and key not in seen:
            seen.add(key)
            unique.append(variant)

    return unique[:2]


def _expand_chunk_context(
    chunk: RetrievedChunk,
    radius: int = _CONTEXT_RADIUS,
) -> RetrievedChunk:
    metadata = chunk.raw_metadata or {}

    try:
        chunk_index = int(metadata.get("chunk_index"))
    except (TypeError, ValueError):
        return chunk

    document_id = chunk.document_id or metadata.get("document_id")
    page_number = chunk.page_number or metadata.get("page_number")

    if not document_id or page_number is None:
        return chunk

    ids = [
        f"{document_id}__chunk_{index}"
        for index in range(
            max(0, chunk_index - radius),
            chunk_index + radius + 1,
        )
    ]

    try:
        store = document_pipeline._get_vector_store(
            document_pipeline.default_config
        )
        collection = store._ensure_collection()
        records = collection.get(
            ids=ids,
            include=["documents", "metadatas"],
        )
    except Exception:
        logger.exception(
            "[research/retriever] Context expansion failed for %s",
            document_id,
        )
        return chunk

    expanded = []

    record_ids = records.get("ids") or []
    documents = records.get("documents") or []
    metadatas = records.get("metadatas") or []

    for index, record_id in enumerate(record_ids):
        record_text = documents[index] if index < len(documents) else ""
        record_meta = metadatas[index] if index < len(metadatas) else {}
        record_meta = record_meta or {}

        if not record_text.strip():
            continue

        if record_meta.get("document_id") != document_id:
            continue

        if str(record_meta.get("page_number")) != str(page_number):
            continue

        try:
            current_index = int(record_meta.get("chunk_index"))
        except (TypeError, ValueError):
            continue

        expanded.append((current_index, record_text.strip()))

    if not expanded:
        return chunk

    expanded.sort(key=lambda item: item[0])

    expanded_metadata = dict(metadata)
    expanded_metadata["context_chunk_indices"] = [
        item[0] for item in expanded
    ]

    return RetrievedChunk(
        text="\n\n".join(item[1] for item in expanded),
        document_id=document_id,
        score=chunk.score,
        page_number=page_number,
        raw_metadata=expanded_metadata,
    )


def _search_one_query(
    query: str,
    top_k: int,
    document_id: Optional[str],
    allowed_document_ids: Optional[List[str]] = None,
):
    try:
        results = document_pipeline.search_documents(
            query=query,
            top_k=top_k,
            document_id=document_id,
            allowed_document_ids=allowed_document_ids,
        ) or []

        # Defence in depth: never return chunks outside the allowed scope.
        if allowed_document_ids is not None:
            allowed = {str(item) for item in allowed_document_ids}
            results = [
                item for item in results
                if str(
                    getattr(item, "document_id", None)
                    or getattr(item, "metadata", {}).get("document_id", "")
                ) in allowed
            ]

        return results
    except DocumentAgentError as exc:
        logger.warning(
            "[research/retriever] DocumentAgentError for %r: %s",
            query,
            exc,
        )
    except Exception:
        logger.exception(
            "[research/retriever] Search failed for %r",
            query,
        )

    return []


def _interleave_results(result_groups):
    """Take one result from each query group in rotating order."""
    output = []
    max_length = max(
        (len(group) for group in result_groups),
        default=0,
    )

    for index in range(max_length):
        for group in result_groups:
            if index < len(group):
                output.append(group[index])

    return output


def build_retriever(
    top_k: int = 5,
    allowed_document_ids: Optional[List[str]] = None,
):
    if not isinstance(top_k, int) or top_k <= 0:
        raise ValueError("top_k must be a positive integer")

    # None preserves trusted internal legacy behaviour.
    # An empty list deliberately means no documents are accessible.
    scoped_ids = None
    if allowed_document_ids is not None:
        scoped_ids = list(dict.fromkeys(
            str(item).strip()
            for item in allowed_document_ids
            if item is not None and str(item).strip()
        ))

    def retriever(
        question: str,
        document_id: Optional[str],
    ) -> List[RetrievedChunk]:

        if not isinstance(question, str) or not question.strip():
            return []

        if scoped_ids is not None:
            if not scoped_ids:
                return []
            if document_id is not None and str(document_id) not in scoped_ids:
                return []

        clean_question = question.strip()
        financial = _is_financial_query(clean_question)

        queries = [clean_question]

        if financial:
            queries.extend(_financial_query_variants(clean_question))
        else:
            queries.extend(_qualitative_query_variants(clean_question))

        per_query_k = min(max(top_k, 5), 10)

        result_groups = []

        for search_query in queries:
            result_groups.append(
                _search_one_query(
                    query=search_query,
                    top_k=per_query_k,
                    document_id=document_id,
                    allowed_document_ids=scoped_ids,
                )
            )

        all_results = _interleave_results(result_groups)

        unique_chunks = []
        seen = set()

        # More room for targeted evidence than the old top_k*2 cap.
        if financial:
            result_limit = min(top_k * 4, 40)
        elif len(queries) > 1:
            result_limit = min(top_k * 3, 30)
        else:
            result_limit = top_k

        for result in all_results:
            chunk = _map_search_result(result)

            if not _normalise_text(chunk.text):
                continue

            # Financial and qualitative answers both benefit from
            # adjacent same-page context and complete paragraphs.
            chunk = _expand_chunk_context(chunk)

            metadata = chunk.raw_metadata or {}

            filename = str(
                metadata.get("original_filename")
                or metadata.get("filename")
                or chunk.document_id
                or ""
            ).strip().lower()

            page = str(chunk.page_number or "")
            context_indices = metadata.get("context_chunk_indices")

            context_key = (
                tuple(context_indices)
                if context_indices
                else _normalise_text(chunk.text)
            )

            key = (filename, page, context_key)

            if key in seen:
                continue

            seen.add(key)
            unique_chunks.append(chunk)

            if len(unique_chunks) >= result_limit:
                break

        logger.debug(
            "[research/retriever] question=%r document_id=%r "
            "searches=%d raw_results=%d unique=%d limit=%d",
            clean_question,
            document_id,
            len(queries),
            sum(len(group) for group in result_groups),
            len(unique_chunks),
            result_limit,
        )

        return unique_chunks

    return retriever
