"""
Research Agent - Answer Synthesis (template-based, no LLM required).

synthesise_answer() takes the already-retrieved chunks from run_research_query()
and produces:
  - A per-sub-question answer drawn directly from the chunk text.
  - A combined final_answer for the original query.
  - Inline source references (document_id, page_number) wherever available.

Design rules:
  - Never invent facts.  Answers are assembled from retrieved text only.
  - If no chunks are available for a sub-question, say so explicitly.
  - Citations use the raw_metadata already present on each RetrievedChunk;
    this module never reads the database or calls the retriever.

Relevance scoring (v2):
  - Detects the financial concept the question is asking about.
  - Boosts lines that contain the target concept AND a numeric value.
  - Penalises lines whose concept contradicts the question intent.
  - Favours lines from the most recent fiscal year when multiple years appear.
"""

from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional, Tuple

from .models import ResearchResult, SubQuestionResult, RetrievedChunk

logger = logging.getLogger(__name__)

# Maximum characters taken from a single chunk when building an answer.
_MAX_CHUNK_CHARS = 600

# ChromaDB distance ceiling (lower = more relevant).
_MAX_SCORE = 2.0

# ---------------------------------------------------------------------------
# Financial concept vocabulary
# ---------------------------------------------------------------------------
# Maps a concept name to (positive keywords, negative keywords).
# Positive keywords: words that identify the target line.
# Negative keywords: words that indicate a *different* concept on the same line.

_CONCEPTS: Dict[str, Tuple[List[str], List[str]]] = {
    "revenue": (
        ["revenue", "turnover", "sales", "income from operations",
         "revenue from operations"],
        ["expense", "cost", "expenditure", "depreciation", "tax",
         "profit", "loss", "cash"],
    ),
    "net_profit": (
        ["profit after tax", "net profit", "profit for the year",
         "profit attributable", "pat"],
        ["revenue", "turnover", "cash flow", "segment", "expense",
         "depreciation", "before tax", "tax expense",
         "working capital changes", "net cash"],
    ),
    "expenses": (
        ["expense", "cost", "expenditure", "total cost"],
        ["revenue", "profit", "tax", "cash"],
    ),
    "total_assets": (
        ["total assets", "assets"],
        ["liability", "liabilities", "equity", "revenue", "profit"],
    ),
    "liabilities": (
        ["total liabilities", "liabilities", "borrowings", "debt"],
        ["assets", "equity", "revenue", "profit"],
    ),
    "ebitda": (
        ["ebitda", "earnings before interest", "operating profit"],
        ["revenue", "net profit", "cash"],
    ),
}


def _detect_concept(question: str) -> Optional[str]:
    """Return the financial concept the question is asking about, or None."""
    q = question.lower()
    # Order matters: more specific before more general
    checks = [
        ("net_profit",   ["net profit", "profit after tax", "pat",
                          "profit for", "net income"]),
        ("ebitda",       ["ebitda", "operating profit", "earnings before"]),
        ("total_assets", ["total assets", "assets"]),
        ("liabilities",  ["liabilities", "total debt", "borrowings"]),
        ("expenses",     ["expense", "cost", "expenditure"]),
        ("revenue",      ["revenue", "turnover", "sales", "total revenue",
                          "revenue from operations"]),
    ]
    for concept, keywords in checks:
        for kw in keywords:
            if kw in q:
                return concept
    return None


# ---------------------------------------------------------------------------
# Numeric detection
# ---------------------------------------------------------------------------

_HAS_NUMBER = re.compile(
    r"[\d,]+(?:\.\d+)?"        # plain numbers like 9,80,136 or 1,234.5
    r"|[\d]+(?:\.\d+)?\s*(?:crore|lakh|million|billion|cr\.?)",
    re.IGNORECASE,
)


def _line_has_number(line: str) -> bool:
    return bool(_HAS_NUMBER.search(line))


# ---------------------------------------------------------------------------
# Fiscal year preference
# ---------------------------------------------------------------------------

_FY_PATTERN = re.compile(
    r"(?:fy|20)\s*[-–]?\s*(?:20)?(\d{2})\b",
    re.IGNORECASE,
)


def _latest_fy_in_text(text: str) -> Optional[int]:
    """Return the highest 2-digit FY year found in text, or None."""
    matches = _FY_PATTERN.findall(text)
    if not matches:
        return None
    return max(int(m) for m in matches)


# ---------------------------------------------------------------------------
# Line-level scoring
# ---------------------------------------------------------------------------

def _score_line(line: str, concept: Optional[str], q_words: set) -> float:
    """Score one line for relevance to the question.

    Returns a float; higher is better.
    Components:
      +2  per q_word found in the line
      +3  if the line contains the target concept keyword
      +2  if the line contains a number (evidence of a reported figure)
      -4  if the line contains a contradicting concept keyword
      +1  if the line appears to be from the most recent FY
    """
    lower = line.lower()
    score: float = 0.0

    # Keyword overlap with the full question
    score += sum(2 for w in q_words if w in lower)

    if concept and concept in _CONCEPTS:
        pos_kws, neg_kws = _CONCEPTS[concept]

        for kw in pos_kws:
            if kw in lower:
                score += 3.0
                break  # only bonus once

        for kw in neg_kws:
            if kw in lower:
                score -= 4.0
                break  # only penalise once

    if _line_has_number(line):
        score += 2.0

    # Extra boost: when asking about net profit, strongly prefer
    # lines that say explicitly 'after tax' or 'after adjustment'.
    if concept == 'net_profit':
        if 'after tax' in lower or 'after adjustment' in lower:
            score += 5.0
        if 'before tax' in lower or 'tax expense' in lower \
                or 'working capital' in lower or 'net cash' in lower:
            score -= 5.0

    return score


# ---------------------------------------------------------------------------
# Sentence / line selection
# ---------------------------------------------------------------------------

def _best_lines(text: str, question: str, max_chars: int) -> str:
    """Select the most relevant lines from a chunk for the given question.

    Splits on newlines first (financial tables are line-oriented), then
    falls back to sentence splitting.  Lines are scored individually and
    the best ones are returned in original order.
    """
    # Prefer line-by-line splitting for table-structured text
    raw_lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(raw_lines) < 2:
        # Fall back to sentence splitting for prose
        raw_lines = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]

    if not raw_lines:
        return text[:max_chars]

    q_words = {w.lower() for w in re.findall(r"\b\w{3,}\b", question)}
    concept  = _detect_concept(question)

    scored = [(i, l, _score_line(l, concept, q_words)) for i, l in enumerate(raw_lines)]
    scored.sort(key=lambda x: x[2], reverse=True)

    # Accept lines with score >= 0.  If none qualify, take the top 1.
    threshold  = 0.0
    qualifying = [(i, l) for i, l, s in scored if s >= threshold]
    if not qualifying:
        qualifying = [(scored[0][0], scored[0][1])]

    # Accumulate up to max_chars in score order, then restore original order
    chosen: Dict[int, str] = {}
    total = 0
    for i, l in qualifying:
        if total + len(l) > max_chars:
            break
        chosen[i] = l
        total += len(l) + 1

    if not chosen:
        # At least include the top-scored line
        chosen[qualifying[0][0]] = qualifying[0][1]

    return "\n".join(chosen[k] for k in sorted(chosen))


# ---------------------------------------------------------------------------
# Citation formatting
# ---------------------------------------------------------------------------

def _format_citation(chunk: RetrievedChunk) -> str:
    """Return a short inline citation from chunk metadata."""
    meta   = chunk.raw_metadata or {}
    doc_id = chunk.document_id or meta.get("document_id", "")
    page   = chunk.page_number  or meta.get("page_number")
    fname  = meta.get("original_filename", "")

    label = fname if fname else (doc_id[:8] + "..." if len(doc_id) > 8 else doc_id)
    if page:
        return "[{}, p.{}]".format(label, page)
    return "[{}]".format(label) if label else ""


# ---------------------------------------------------------------------------
# Per-sub-question answer
# ---------------------------------------------------------------------------

def _answer_one(sq_result: SubQuestionResult) -> str:
    """Compose a single-sub-question answer from its retrieved chunks."""
    question = sq_result.sub_question.text
    chunks   = [c for c in sq_result.chunks
                if c.score is None or c.score <= _MAX_SCORE]

    if not chunks:
        return (
            "No relevant information was found in the indexed documents "
            "for this question."
        )

    # Score chunks by their best-line score for this question
    concept = _detect_concept(question)
    q_words = {w.lower() for w in re.findall(r"\b\w{3,}\b", question)}

    def chunk_score(c: RetrievedChunk) -> float:
        lines = [l.strip() for l in c.text.splitlines() if l.strip()]
        if not lines:
            return 0.0
        return max(_score_line(l, concept, q_words) for l in lines)

    ranked = sorted(chunks, key=chunk_score, reverse=True)

    parts: List[str] = []
    for chunk in ranked[:3]:   # top-3 chunks at most
        snippet  = _best_lines(chunk.text, question, _MAX_CHUNK_CHARS)
        citation = _format_citation(chunk)
        if snippet.strip():
            parts.append(
                "{} {}".format(snippet.rstrip(), citation) if citation else snippet
            )

    if not parts:
        return (
            "The retrieved documents do not contain a clear answer to this question."
        )

    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def synthesise_answer(result: ResearchResult) -> ResearchResult:
    """Populate SubQuestionResult.answer and ResearchResult.final_answer.

    Uses retrieved chunks only.  Never reads the database, calls the
    retriever, or contacts any external service.
    """
    logger.info("[synthesiser] Synthesising answers for %d sub-question(s)",
                len(result.sub_results))

    sub_answers: List[str] = []
    for sr in result.sub_results:
        answer = _answer_one(sr)
        sr.answer = answer
        sub_answers.append("{}  {}".format(sr.sub_question.text, answer))

    if not sub_answers:
        result.final_answer = (
            "No documents are indexed yet. "
            "Upload and index a document first, then ask your question."
        )
    elif all("No relevant information" in a or "do not contain" in a
             for a in sub_answers):
        result.final_answer = (
            "No relevant information was found in the indexed documents. "
            "Try uploading a document that contains the requested data."
        )
    elif len(sub_answers) == 1:
        result.final_answer = result.sub_results[0].answer
    else:
        sections: List[str] = []
        for i, sr in enumerate(result.sub_results, start=1):
            sections.append(
                "{}. {}\n{}".format(i, sr.sub_question.text, sr.answer or "")
            )
        result.final_answer = "\n\n".join(sections)

    logger.info("[synthesiser] final_answer length: %d chars",
                len(result.final_answer or ""))
    return result
