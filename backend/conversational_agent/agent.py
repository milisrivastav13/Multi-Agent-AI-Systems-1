
"""Session-aware, evidence-grounded Conversational Agent."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any


def _get_gemini_client():
    """Load local environment settings and create the Gemini client."""
    from dotenv import load_dotenv

    project_root = Path(__file__).resolve().parents[2]
    load_dotenv(project_root / ".env", override=False)

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    from google import genai

    return genai.Client(api_key=api_key)


def _gemini_text(client, prompt: str, system_instruction: str) -> str:
    from google.genai import types

    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.2,
            max_output_tokens=1400,
        ),
    )
    return (response.text or "").strip()


def _contextualise_question(
    client,
    question: str,
    conversation_history: list[dict[str, str]],
) -> str:
    """Resolve references in a follow-up without changing its intent."""
    if not conversation_history:
        return question

    history_text = "\n".join(
        f"{item.get('role', 'user')}: {item.get('content', '')[:1200]}"
        for item in conversation_history[-8:]
        if item.get("content")
    )

    try:
        rewritten = _gemini_text(
            client,
            (
                "Recent conversation:\n"
                f"{history_text}\n\n"
                f"Latest user question:\n{question}\n\n"
                "Rewrite the latest question as a standalone search query "
                "only if it depends on earlier conversation context. "
                "Preserve the user's exact intent, company, metric, and "
                "reporting period. Do not answer the question. "
                "If it is already standalone, return it unchanged. "
                "Return only the rewritten question."
            ),
            (
                "You rewrite financial research questions for document "
                "retrieval. Never invent a company, metric, or reporting year."
            ),
        )
        return rewritten.strip().strip('"') or question
    except Exception:
        return question


def _build_evidence_context(chunks: list[Any]) -> tuple[str, list[dict[str, str]]]:
    """Build source-labelled evidence blocks from retrieved PDF chunks."""
    from backend.conversational_agent.synthesiser import (
        _citation,
        _chunk_text,
    )

    blocks = []
    sources = []
    seen = set()

    for chunk in chunks[:16]:
        text = _chunk_text(chunk)
        if not text:
            continue

        citation = _citation(chunk)
        key = (citation, text[:300])
        if key in seen:
            continue
        seen.add(key)

        blocks.append(f"{citation}\n{text[:4500]}")
        sources.append({
            "citation": citation,
            "document": citation,
            "page": str(getattr(chunk, "page_number", "") or ""),
        })

    return "\n\n---\n\n".join(blocks), sources


def _synthesise_with_gemini(
    client,
    question: str,
    history: list[dict[str, str]],
    evidence_context: str,
) -> str:
    history_text = "\n".join(
        f"{item.get('role', 'user')}: {item.get('content', '')[:1000]}"
        for item in history[-6:]
        if item.get("content")
    ) or "No earlier conversation."

    return _gemini_text(
        client,
        (
            f"Recent conversation (for context only):\n{history_text}\n\n"
            f"Current user question:\n{question}\n\n"
            f"Retrieved evidence from this workspace's PDFs:\n"
            f"{evidence_context}\n\n"
            "Answer the current question using only the retrieved evidence. "
            "Use earlier conversation only to understand references in the "
            "current question; it is not evidence. Attach the exact source "
            "citation label supplied above to every factual finding. "
            "Never invent numbers, units, dates, page numbers, or sources. "
            "If the evidence is insufficient, say what could not be verified. "
            "For comparisons, clearly distinguish each reporting period. "
            "Use a clear, professional, concise financial-research style."
        ),
        (
            "You are FinSight's evidence-first financial research assistant. "
            "You must not use outside knowledge to fill gaps in the supplied "
            "PDF evidence. Do not fabricate or alter citation labels. "
            "If the sources do not support an answer, explicitly say so."
        ),
    )


def run_conversational_agent(
    retrieval_query: str,
    selected_document_id: str | None,
    session_document_ids: list[str],
    top_k: int = 5,
    conversation_history: list[dict[str, str]] | None = None,
) -> tuple[dict[str, Any], str]:
    """Retrieve workspace-scoped PDF evidence and generate a grounded answer."""

    from backend.research_agent import build_retriever, run_research_query
    from backend.conversational_agent.synthesiser import synthesise_answer

    if not session_document_ids:
        raise ValueError("No indexed documents are available in this workspace.")

    history = conversation_history or []
    client = None
    contextual_query = retrieval_query

    try:
        client = _get_gemini_client()
        contextual_query = _contextualise_question(
            client, retrieval_query, history
        )
    except Exception:
        # Retrieval and the existing answer fallback remain available.
        client = None

    base_retriever = build_retriever(top_k=top_k)
    retrieved_chunks = []
    retrieved_keys = set()

    def session_scoped_retriever(query, requested_document_id=None):
        target_ids = (
            [requested_document_id]
            if requested_document_id
            else (
                [selected_document_id]
                if selected_document_id
                else session_document_ids
            )
        )

        collected = []
        seen = set()

        for indexed_id in target_ids:
            if indexed_id not in session_document_ids:
                continue

            chunks = base_retriever(query, indexed_id) or []

            for chunk in chunks:
                key = (
                    getattr(chunk, "document_id", indexed_id),
                    getattr(chunk, "page_number", None),
                    (getattr(chunk, "text", "") or "")[:500],
                )

                if key in seen:
                    continue

                seen.add(key)
                collected.append(chunk)

                if key not in retrieved_keys:
                    retrieved_keys.add(key)
                    retrieved_chunks.append(chunk)

        return collected[:max(top_k * 4, top_k)]

    result = run_research_query(
        contextual_query,
        selected_document_id,
        session_scoped_retriever,
    )

    response_data = result.to_dict()
    response_data["chunk_count"] = len(retrieved_chunks)

    assistant_text = ""
    sources = []

    if retrieved_chunks and client is not None:
        try:
            evidence_context, sources = _build_evidence_context(
                retrieved_chunks
            )
            if evidence_context:
                assistant_text = _synthesise_with_gemini(
                    client,
                    retrieval_query,
                    history,
                    evidence_context,
                )
                if assistant_text:
                    response_data["synthesis_engine"] = "gemini"
                    response_data["model"] = os.getenv(
                        "GEMINI_MODEL", "gemini-3.5-flash-lite"
                    )
        except Exception as exc:
            response_data["synthesis_warning"] = (
                f"Gemini synthesis fallback: {type(exc).__name__}"
            )

    if not assistant_text and retrieved_chunks:
        try:
            assistant_text = synthesise_answer(
                question=contextual_query,
                chunks=retrieved_chunks,
                max_sentences=8,
            )
            response_data["synthesis_engine"] = "local_fallback"
        except Exception as exc:
            response_data["synthesis_warning"] = (
                f"Local synthesis fallback: {type(exc).__name__}"
            )

    if not assistant_text:
        sub_answers = [
            item.get("answer", "").strip()
            for item in response_data.get("sub_results", [])
            if item.get("answer", "").strip()
        ]
        assistant_text = (
            response_data.get("final_answer")
            or "\n\n".join(sub_answers)
            or (
                "No relevant content was retrieved from the selected "
                "workspace documents. Try rephrasing your question."
            )
        )
        response_data.setdefault("synthesis_engine", "research_fallback")

    response_data["final_answer"] = assistant_text
    response_data["agent"] = "conversational"
    response_data["conversation_mode"] = "session_scoped"
    response_data["sources"] = sources
    response_data["contextualized_query"] = contextual_query

    return response_data, assistant_text
