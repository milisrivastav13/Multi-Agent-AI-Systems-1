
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


def _gemini_text(
    client,
    prompt: str,
    system_instruction: str,
    max_output_tokens: int = 700,
) -> str:
    from google.genai import types

    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.2,
            max_output_tokens=max_output_tokens,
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


def _build_evidence_context(
    chunks: list[Any],
    question: str = "",
) -> tuple[str, list[dict[str, str]]]:
    """Select concise, query-relevant evidence and matching sources."""
    import re

    query_terms = {
        token.lower()
        for token in re.findall(r"[a-zA-Z0-9]+", question)
        if len(token) > 2
    }

    ranked = []
    for chunk in chunks:
        raw_text = getattr(chunk, "text", "") or ""
        text = str(raw_text).strip()
        if not text:
            continue

        words = {
            token.lower()
            for token in re.findall(r"[a-zA-Z0-9]+", text)
            if len(token) > 2
        }
        score = len(query_terms.intersection(words))

        # Prefer chunks containing the requested period and reporting basis.
        lowered = text.lower()
        for term in ("consolidated", "standalone", "fy2023", "2023"):
            if term in question.lower() and term in lowered:
                score += 2

        ranked.append((score, chunk, text))

    ranked.sort(key=lambda item: item[0], reverse=True)
    selected = ranked[:3]

    blocks = []
    sources = []
    seen = set()

    for _, chunk, text in selected:
        document_id = str(getattr(chunk, "document_id", "") or "Indexed document")
        page = getattr(chunk, "page_number", None)
        excerpt = text[:1800]

        key = (document_id, str(page), excerpt[:250])
        if key in seen:
            continue
        seen.add(key)

        citation = f"[Source: {document_id}"
        if page:
            citation += f", p. {page}"
        citation += "]"

        blocks.append(f"{citation}\\n{excerpt}")
        sources.append({
            "citation": citation,
            "document": document_id,
            "page": str(page or ""),
            "excerpt": excerpt,
        })

    return "\\n\\n---\\n\\n".join(blocks), sources


def _synthesise_with_gemini(
    client,
    question: str,
    history: list[dict[str, str]],
    evidence_context: str,
) -> str:
    history_text = "\\n".join(
        f"{item.get('role', 'user')}: {item.get('content', '')[:1000]}"
        for item in history[-6:]
        if item.get("content")
    ) or "No earlier conversation."

    lowered = question.lower()
    comparison_terms = (
        "compare", "comparison", "difference", "versus",
        " vs ", "year over year", "year-on-year",
        "both years", "compared with",
    )
    direct_starters = (
        "what was", "what is", "what were", "how much",
        "when was", "how many",
    )
    is_direct_fact = (
        lowered.strip().startswith(direct_starters)
        and not any(term in lowered for term in comparison_terms)
    )

    if is_direct_fact:
        answer_instruction = (
            "IMPORTANT OUTPUT RULE: This is a direct factual question. "
            "Return ONLY one concise sentence containing the requested "
            "answer, exact value, unit, period and source citation. "
            "Do not include bullets, headings, tables, explanations, "
            "other years, unrelated metrics, or copied PDF text. "
            "If the exact answer is not supported, say so in one sentence."
        )
        output_limit = 120
    else:
        answer_instruction = (
            "Answer the current question using only the retrieved evidence. "
            "Use concise structured bullets where useful. Do not reproduce "
            "full tables or long PDF excerpts. Cite every factual claim."
        )
        output_limit = 450

    prompt = (
        f"Recent conversation (for context only):\\n{history_text}\\n\\n"
        f"Current user question:\\n{question}\\n\\n"
        f"{answer_instruction}\\n\\n"
        f"Retrieved evidence from this workspace's PDFs:\\n"
        f"{evidence_context}\\n\\n"
        "Use earlier conversation only to understand references in the "
        "current question; it is not evidence. Attach the exact source "
        "citation label supplied above to every factual finding. "
        "Never invent numbers, units, dates, page numbers, or sources. "
        "For comparisons, clearly distinguish each reporting period. "
        "Use a clear, professional financial-research style."
    )

    return _gemini_text(
        client,
        prompt,
        (
            "You are FinSight's evidence-first financial research assistant. "
            "Use only the supplied PDF evidence. Do not fabricate or alter "
            "citation labels. If the sources do not support an answer, "
            "explicitly say so. Follow the requested answer length strictly."
        ),
        max_output_tokens=output_limit,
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
                retrieved_chunks,
                retrieval_query,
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
                max_sentences=3,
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
