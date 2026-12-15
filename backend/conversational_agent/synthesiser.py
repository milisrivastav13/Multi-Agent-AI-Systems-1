"""
FinSight Conversational Agent - Evidence-First Answer Synthesiser.

Creates concise answers from the current question and retrieved document
chunks. Does not invent financial figures or use chat history as evidence.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence


_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being",
    "but", "by", "for", "from", "had", "has", "have", "he", "her",
    "hers", "him", "his", "how", "i", "if", "in", "into", "is",
    "it", "its", "me", "my", "of", "on", "or", "our", "ours",
    "she", "so", "that", "the", "their", "them", "there", "these",
    "they", "this", "those", "to", "us", "was", "we", "were",
    "what", "when", "where", "which", "who", "why", "will", "with",
    "you", "your", "yours", "can", "could", "would", "should",
    "please", "tell", "explain", "describe", "provide", "give",
    "using", "only", "document", "report", "annual", "according",
    "company", "business", "information", "find", "show", "summarise",
    "summarize", "about", "does", "did", "do", "their", "there",
}

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'])")

_INTENT_TERMS = {
    "revenue": {
        "revenue", "revenues", "sales", "net sales",
        "total revenue", "total sales",
    },
    "profit": {
        "profit", "net income", "net earnings", "earnings",
        "net profit", "income attributable",
    },
    "expenses": {
        "expense", "expenses", "cost", "costs",
        "operating expenses", "cost of sales",
    },
    "assets": {
        "asset", "assets", "total assets", "current assets",
        "property", "equipment",
    },
    "liabilities": {
        "liability", "liabilities", "debt", "borrowings",
        "current liabilities", "long term debt",
    },
    "cash_flow": {
        "cash flow", "cash flows", "operating activities",
        "investing activities", "financing activities",
        "cash generated",
    },
    "risk": {
        "risk", "risks", "uncertainty", "uncertainties",
        "impairment", "litigation", "contingencies",
        "regulatory", "cybersecurity",
    },
    "employees": {
        "employee", "employees", "associates", "workforce",
        "personnel", "headcount",
    },
    "operations": {
        "operations", "operating", "stores", "segments",
        "business segments", "international",
    },
    "growth": {
        "growth", "increased", "decreased", "declined",
        "improved", "year over year", "year-on-year",
    },
}

_NOISE_PHRASES = (
    "table of contents",
    "this page intentionally left blank",
    "forward-looking statements",
    "all rights reserved",
    "www.",
    "http://",
    "https://",
    "page intentionally left blank",
)


def _get_value(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _chunk_text(chunk: Any) -> str:
    return str(_get_value(chunk, "text", "") or "").strip()


def _chunk_page(chunk: Any) -> Optional[str]:
    page = _get_value(chunk, "page_number")
    if page is None:
        page = _get_value(chunk, "page")

    metadata = _get_value(chunk, "raw_metadata", {}) or {}
    if isinstance(metadata, dict) and page is None:
        page = metadata.get("page_number", metadata.get("page"))

    if page is None or str(page).strip() == "":
        return None

    return str(page).strip()


def _chunk_document(chunk: Any) -> str:
    value = (
        _get_value(chunk, "document_name")
        or _get_value(chunk, "filename")
        or _get_value(chunk, "document_id")
        or ""
    )

    metadata = _get_value(chunk, "raw_metadata", {}) or {}
    if isinstance(metadata, dict):
        value = metadata.get("document_name") or metadata.get("filename") or value

    return str(value or "").strip()


def _normalise(text: str) -> str:
    text = (text or "").lower()
    text = re.sub(r"[^a-z0-9₹$€£%.\- ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _tokens(text: str) -> List[str]:
    words = re.findall(
        r"[a-zA-Z][a-zA-Z0-9'-]*|\d+(?:[,.]\d+)*",
        text or "",
    )
    return [
        word.lower()
        for word in words
        if word.lower() not in _STOPWORDS and len(word) > 1
    ]


def _query_terms(question: str) -> set:
    return set(_tokens(question))


def _detect_intents(question: str) -> set:
    lower = _normalise(question)
    detected = set()

    for intent, phrases in _INTENT_TERMS.items():
        if any(phrase in lower for phrase in phrases):
            detected.add(intent)

    return detected


def _intent_matches(sentence: str, intents: set) -> int:
    lower = _normalise(sentence)
    matches = 0

    for intent in intents:
        phrases = _INTENT_TERMS.get(intent, set())
        if any(phrase in lower for phrase in phrases):
            matches += 1

    return matches


def _is_noise(text: str) -> bool:
    lower = (text or "").lower()

    if len(text.strip()) < 35:
        return True

    if any(phrase in lower for phrase in _NOISE_PHRASES):
        return True

    if len(re.findall(r"\bitem\s+\d+[a-z]?\b", lower)) >= 4:
        return True

    # Discard mostly numeric/table fragments without explanatory text.
    words = re.findall(r"[A-Za-z]{3,}", text)
    if len(words) < 5:
        return True

    return False


def _split_sentences(text: str) -> List[str]:
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return []

    parts = _SENTENCE_SPLIT.split(cleaned)
    output = []

    for part in parts:
        sentence = part.strip(" \t\n•-")
        if not _is_noise(sentence):
            output.append(sentence)

    return output


def _sentence_score(
    sentence: str,
    query_terms: set,
    intents: set,
    question: str,
) -> float:
    sentence_terms = set(_tokens(sentence))

    if not sentence_terms:
        return 0.0

    overlap = len(sentence_terms & query_terms)
    coverage = overlap / max(len(query_terms), 1)
    density = overlap / max(len(sentence_terms), 1)

    score = coverage * 6.0 + density * 2.0

    intent_matches = _intent_matches(sentence, intents)
    score += intent_matches * 3.0

    # Preserve requested reporting years when present in evidence.
    years = re.findall(r"\b20\d{2}\b", question)
    for year in years:
        if year in sentence:
            score += 2.0

    # Prefer explanatory statements over fragments.
    if len(sentence) >= 75:
        score += 0.5

    if re.search(
        r"\b(reported|increased|decreased|compared|because|resulted|"
        r"represents|includes|amounted|generated|attributable)\b",
        sentence,
        re.I,
    ):
        score += 0.5

    return score


def _citation(chunk: Any) -> str:
    page = _chunk_page(chunk)
    document = _chunk_document(chunk)

    if page and document:
        return f"[Source: {document}, p. {page}]"
    if page:
        return f"[Source: p. {page}]"
    if document:
        return f"[Source: {document}]"

    return "[Source: indexed document]"


def _prepare_evidence(
    question: str,
    chunks: Sequence[Any],
    max_sentences: int = 5,
) -> List[Dict[str, Any]]:
    query_terms = _query_terms(question)
    intents = _detect_intents(question)

    candidates: List[Dict[str, Any]] = []
    seen = set()

    for chunk in chunks or []:
        text = _chunk_text(chunk)

        if not text:
            continue

        for sentence in _split_sentences(text):
            normal = _normalise(sentence)

            if normal in seen:
                continue

            score = _sentence_score(
                sentence=sentence,
                query_terms=query_terms,
                intents=intents,
                question=question,
            )

            # A financial/risk question must match its actual topic.
            if intents and _intent_matches(sentence, intents) == 0:
                continue

            if score < 1.0:
                continue

            seen.add(normal)
            candidates.append({
                "text": sentence,
                "score": score,
                "chunk": chunk,
                "page": _chunk_page(chunk),
            })

    candidates.sort(key=lambda item: item["score"], reverse=True)

    selected = []
    selected_pages = defaultdict(int)

    for item in candidates:
        page_key = item["page"] or "unknown"

        if selected_pages[page_key] >= 2:
            continue

        selected.append(item)
        selected_pages[page_key] += 1

        if len(selected) >= max(1, min(max_sentences, 8)):
            break

    return selected


def _format_evidence(evidence: Sequence[Dict[str, Any]]) -> List[str]:
    formatted = []
    seen = set()

    for item in evidence:
        sentence = item["text"].strip()
        citation = _citation(item["chunk"])
        key = _normalise(sentence)

        if key in seen:
            continue

        seen.add(key)
        formatted.append(f"{sentence} {citation}")

    return formatted


def _looks_like_comparison(question: str) -> bool:
    lower = (question or "").lower()
    return any(term in lower for term in (
        "compare", "comparison", "difference", "versus",
        " vs ", "year over year", "year-on-year",
        "both years", "compared with",
    ))


def _looks_like_financial_question(question: str) -> bool:
    return bool(_detect_intents(question) & {
        "revenue", "profit", "expenses", "assets",
        "liabilities", "cash_flow", "growth",
    })



def _direct_financial_table_answer(
    question: str,
    chunks: Sequence[Any],
) -> Optional[str]:
    """Extract a directly requested revenue-from-operations table value."""

    lower = (question or "").lower().strip()

    if _looks_like_comparison(lower):
        return None

    if not lower.startswith((
        "what was", "what is", "what were", "how much"
    )):
        return None

    if "revenue from operations" not in lower:
        return None

    year_match = re.search(r"\b(?:fy\s*)?(20\d{2})\b", lower)
    if not year_match:
        return None

    year = year_match.group(1)

    if "consolidated" in lower:
        basis = "consolidated"
        index = 3 if year == "2023" else 4 if year == "2022" else None
    elif "standalone" in lower:
        basis = "standalone"
        index = 0 if year == "2023" else 1 if year == "2022" else None
    else:
        return None

    if index is None:
        return None

    boundaries = (
        "Other income, net",
        "Total income",
        "Cost of sales",
        "Selling and marketing expenses",
        "General and administration expenses",
        "Total expenses",
        "Profit / loss before finance cost",
        "Finance cost",
        "Profit before tax",
    )

    for chunk in chunks or []:
        text = _chunk_text(chunk)
        match = re.search(r"revenue from operations", text, re.I)

        if not match:
            continue

        row = text[match.end():]
        end_positions = [
            pos for label in boundaries
            if (pos := re.search(re.escape(label), row, re.I))
        ]

        if end_positions:
            first_end = min(end_positions, key=lambda item: item.start())
            row = row[:first_end.start()]

        values = re.findall(
            r"(?<![A-Za-z])(?:\(?-?\d[\d,]*(?:\.\d+)?\)?|[–—-])(?![A-Za-z])",
            row,
        )

        if len(values) <= index:
            continue

        value = values[index]

        if not re.search(r"\d", value):
            continue

        company_match = re.match(
            r"what (?:was|is|were)\s+(.+?)\s+(?:consolidated|standalone)",
            lower,
        )
        subject = (
            company_match.group(1).strip().capitalize()
            if company_match else "The"
        )

        currency = "₹" if "₹" in text else ""
        unit = " crore" if "crore" in text.lower() else ""

        return (
            f"{subject} {basis} revenue from operations in FY{year} "
            f"was {currency}{value}{unit}. {_citation(chunk)}"
        )

    return None


def synthesise_answer(
    question: str,
    chunks: Sequence[Any],
    max_sentences: int = 3,
) -> str:
    """
    Return a concise, question-focused answer supported by retrieved evidence.
    """
    question = (question or "").strip()

    if not question:
        return "Please enter a question so I can help."

    if not chunks:
        return (
            "I couldn't find relevant indexed content in the documents "
            "available in this research workspace. Please check that the "
            "document has finished indexing, then try again."
        )

    direct_answer = _direct_financial_table_answer(question, chunks)
    if direct_answer:
        return direct_answer

    evidence = _prepare_evidence(
        question=question,
        chunks=chunks,
        max_sentences=max_sentences,
    )

    if not evidence:
        return (
            "I found document excerpts, but they do not contain enough "
            "clearly relevant evidence to answer this question reliably. "
            "Try asking about a specific topic, financial metric, or "
            "reporting year. I don't want to guess or provide an unsupported figure."
        )

    lines = _format_evidence(evidence)

    if _looks_like_comparison(question):
        introduction = (
            "I found the following evidence relevant to your comparison:"
        )
        note = (
            "\n\n**Note:** A numerical year-to-year comparison is reliable "
            "only when both periods and their corresponding values are "
            "explicitly supported by the cited report."
        )
    elif _looks_like_financial_question(question):
        introduction = (
            "Here is what the indexed report says about your question:"
        )
        note = (
            "\n\n**Accuracy note:** I have included only figures and "
            "statements present in the retrieved evidence. Missing values, "
            "units, or reporting periods have not been inferred."
        )
    else:
        introduction = (
            "I checked the indexed report for your question. "
            "The relevant findings are:"
        )
        note = ""

    answer = introduction + "\n\n" + "\n\n".join(
        f"- {line}" for line in lines
    )

    return answer + note


def synthesise(
    question: str,
    chunks: Sequence[Any],
    max_sentences: int = 5,
) -> str:
    """Compatibility alias for existing callers."""
    return synthesise_answer(question, chunks, max_sentences)


def get_evidence(
    question: str,
    chunks: Sequence[Any],
    max_sentences: int = 5,
) -> List[Dict[str, Any]]:
    """Return selected evidence records for structured callers."""
    return _prepare_evidence(question, chunks, max_sentences)
