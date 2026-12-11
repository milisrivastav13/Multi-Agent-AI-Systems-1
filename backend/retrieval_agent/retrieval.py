"""Retrieval and source citation for the Research Agent.

Wraps document_agent's VectorStore.search() and returns chunks together with a
ready-to-use citation (file name + page number).
"""
from typing import Dict, List, Optional

from backend.document_agent.config import DocumentAgentConfig, default_config
from backend.document_agent.pipeline import _get_vector_store


def format_citation(filename: str, page: Optional[int]) -> str:
    if page is None:
        return f"Source: {filename}, page unknown"
    return f"Source: {filename}, Page {page}"


def retrieve(
    query: str,
    top_k: int = 5,
    document_ids: Optional[List[str]] = None,
    max_distance: Optional[float] = None,
    config: Optional[DocumentAgentConfig] = None,
) -> List[Dict]:
    """Return the most relevant chunks for `query`, each with a citation.

    document_ids: restrict to these documents. If None, search all documents.
                  With several ids, top_k applies to each document.
    max_distance: drop chunks whose distance is larger (lower = more similar).
    Results are sorted best first. Empty list means nothing relevant was found.
    """
    if not query or not query.strip():
        return []

    store = _get_vector_store(config if config is not None else default_config)
    targets = document_ids if document_ids else [None]

    raw = []
    for doc_id in targets:
        raw.extend(store.search(query, top_k=top_k, document_id=doc_id))

    # best (smallest distance) first; None scores go last
    raw.sort(key=lambda r: (r.score is None, r.score if r.score is not None else 0))

    out, seen = [], set()
    for r in raw:
        meta = r.metadata or {}
        if max_distance is not None and r.score is not None and r.score > max_distance:
            continue
        filename = meta.get("original_filename", "unknown file")
        page = meta.get("page_number")
        key = (meta.get("document_id"), page, r.text[:80])
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "text": r.text,
            "filename": filename,
            "page_number": page,
            "document_id": meta.get("document_id"),
            "company_name": meta.get("company_name"),
            "distance": r.score,
            "citation": format_citation(filename, page),
        })
    return out


def retrieve_many(
    queries: List[str],
    top_k: int = 5,
    document_ids: Optional[List[str]] = None,
    max_distance: Optional[float] = None,
) -> Dict[str, List[Dict]]:
    """For multi-part questions: one retrieval per sub-question."""
    return {q: retrieve(q, top_k, document_ids, max_distance) for q in queries}
