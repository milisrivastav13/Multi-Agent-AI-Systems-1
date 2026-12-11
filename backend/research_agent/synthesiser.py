
"""
Evidence-based Research Agent answer synthesis.

Uses retrieved document chunks only. Selects financial evidence,
preserves source citations, interprets financial table columns and
avoids mixing standalone and consolidated figures.
"""

from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional, Tuple

from .models import ResearchResult, SubQuestionResult, RetrievedChunk

logger = logging.getLogger(__name__)

_MAX_CHUNK_CHARS = 600
_MAX_EVIDENCE_CHUNKS = 3
_MAX_EVIDENCE_LINES = 2

_WORD_RE = re.compile(r"\b[a-zA-Z]{3,}\b")
_WHITESPACE_RE = re.compile(r"\s+")

_HAS_NUMBER = re.compile(
    r"(?<![A-Za-z])"
    r"(?:\(?-?\d[\d,]*(?:\.\d+)?\)?|"
    r"\d+(?:\.\d+)?\s*(?:crore|lakh|million|billion|cr\.?))",
    re.IGNORECASE,
)

_NUMBER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z])"
    r"(?:\(?-?\d[\d,]*(?:\.\d+)?\)?|[—–])"
)

_STOP_WORDS = {
    "what", "was", "were", "the", "for", "and", "from",
    "with", "that", "this", "show", "tell", "give", "about",
    "company", "please", "during", "year", "fiscal",
    "its", "their", "does", "did", "how", "much",
    "which", "are", "has", "have", "had",
}

_CONCEPTS: Dict[str, Tuple[List[str], List[str]]] = {
    "revenue": (
        [
            "revenue from operations",
            "total revenue",
            "revenue",
            "turnover",
            "sales",
        ],
        [
            "expense",
            "expenditure",
            "depreciation",
            "tax expense",
            "profit",
            "cash flow",
        ],
    ),
    "net_profit": (
        [
            "profit after tax",
            "net profit",
            "profit for the year",
            "profit attributable",
            "profit for the period",
            "pat",
        ],
        [
            "profit before tax",
            "profit before exceptional",
            "tax expense",
            "income tax expense",
            "net cash",
            "cash flow",
            "working capital",
        ],
    ),
    "expenses": (
        [
            "total expenses",
            "total expenditure",
            "total operating expenses",
            "expenses",
            "expenditure",
        ],
        [
            "revenue",
            "profit",
            "total income",
            "cash flow",
        ],
    ),
    "total_assets": (
        ["total assets", "assets"],
        ["liabilities", "revenue", "profit"],
    ),
    "liabilities": (
        ["total liabilities", "liabilities", "borrowings", "debt"],
        ["assets", "revenue", "profit"],
    ),
    "ebitda": (
        ["ebitda", "earnings before interest"],
        ["net profit", "cash flow"],
    ),
}


# ---------------------------------------------------------------------
# Concept detection
# ---------------------------------------------------------------------

def _detect_concept(question: str) -> Optional[str]:
    """Identify the main financial concept requested."""
    q = question.lower()

    checks = [
        ("ebitda", ["ebitda", "earnings before interest"]),
        ("total_assets", ["total assets"]),
        ("liabilities", [
            "total liabilities", "liabilities",
            "total debt", "borrowings",
        ]),
        ("expenses", [
            "total expenses", "expenses", "expense",
            "expenditure", "operating costs",
        ]),
        ("revenue", [
            "revenue", "turnover", "sales",
        ]),
        ("net_profit", [
            "profit after tax", "net profit",
            "profit for the year", "profit attributable",
            "net income", "pat", "profit",
        ]),
    ]

    for concept, keywords in checks:
        if any(keyword in q for keyword in keywords):
            return concept

    return None


def _question_words(question: str) -> set:
    """Extract meaningful query terms."""
    return {
        word.lower()
        for word in _WORD_RE.findall(question or "")
        if word.lower() not in _STOP_WORDS
    }


# ---------------------------------------------------------------------
# Fiscal-year handling
# ---------------------------------------------------------------------

def _requested_year(question: str) -> Optional[int]:
    """Return the explicitly requested four-digit fiscal year."""
    match = re.search(
        r"\b(?:FY\s*)?(20\d{2})\b",
        question or "",
        re.IGNORECASE,
    )
    return int(match.group(1)) if match else None


def _year_bonus(line: str, question: str) -> float:
    """Prefer evidence explicitly containing the requested year."""
    requested = _requested_year(question)

    if requested is None:
        return 0.0

    if str(requested) in line:
        return 2.0

    return 0.0


# ---------------------------------------------------------------------
# Financial table segmentation
# ---------------------------------------------------------------------

_ROW_LABELS = (
    "revenue from operations",
    "total revenue",
    "other income",
    "total income",
    "total expenses",
    "total expenditure",
    "employee benefit expenses",
    "cost of technical sub-contractors",
    "profit before finance costs",
    "profit before exceptional items",
    "profit before exceptional item",
    "profit before tax",
    "profit after tax",
    "profit for the year",
    "profit for the period",
    "profit attributable",
    "net profit",
    "total assets",
    "total liabilities",
    "earnings per share",
    "income tax expense",
    "tax expense",
)

_ROW_SPLIT_RE = re.compile(
    r"(?i)(?=\b(?:"
    + "|".join(
        re.escape(label)
        for label in _ROW_LABELS
    )
    + r")\b)"
)


def _extract_lines(text: str) -> List[str]:
    """Split extracted text into readable evidence rows."""
    if not text or not text.strip():
        return []

    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip()
    ]

    output: List[str] = []

    for line in lines:
        matches = list(_ROW_SPLIT_RE.finditer(line))

        if len(matches) >= 2 or len(line) > 250:
            segments = _ROW_SPLIT_RE.split(line)

            output.extend(
                segment.strip()
                for segment in segments
                if segment.strip()
            )
        else:
            output.append(line)

    return output


# ---------------------------------------------------------------------
# Evidence scoring
# ---------------------------------------------------------------------

def _score_line(
    line: str,
    concept: Optional[str],
    q_words: set,
    question: str = "",
) -> float:
    """Score an evidence line. Higher scores indicate stronger evidence."""
    lower = line.lower()
    score = 0.0

    score += sum(
        1.0 for word in q_words if word in lower
    )

    if _HAS_NUMBER.search(line):
        score += 2.0

    if concept and concept in _CONCEPTS:
        positive, negative = _CONCEPTS[concept]

        matched_positive = next(
            (term for term in positive if term in lower),
            None,
        )

        matched_negative = next(
            (term for term in negative if term in lower),
            None,
        )

        if matched_positive:
            score += 7.0

            if concept == "net_profit":
                if matched_positive in {
                    "profit after tax",
                    "net profit",
                    "profit for the year",
                    "profit for the period",
                }:
                    score += 3.0

        if matched_negative:
            score -= 8.0

        if concept == "expenses" and "total expenses" in lower:
            score += 4.0

        if concept == "revenue" and "revenue from operations" in lower:
            score += 3.0

    if concept == "net_profit":
        if "before tax" in lower:
            score -= 12.0

        if "tax expense" in lower:
            score -= 8.0

        if "after tax" in lower:
            score += 3.0

    score += _year_bonus(line, question)

    return score


# ---------------------------------------------------------------------
# Best evidence line selection
# ---------------------------------------------------------------------

def _best_lines(
    text: str,
    question: str,
    max_chars: int = _MAX_CHUNK_CHARS,
) -> str:
    """Select only the strongest relevant evidence lines."""
    lines = _extract_lines(text)

    if not lines:
        return ""

    concept = _detect_concept(question)
    q_words = _question_words(question)

    scored = [
        (
            index,
            line,
            _score_line(line, concept, q_words, question),
        )
        for index, line in enumerate(lines)
    ]

    scored.sort(
        key=lambda item: item[2],
        reverse=True,
    )

    if concept:
        positive_terms = _CONCEPTS[concept][0]

        qualifying = [
            item for item in scored
            if any(
                term in item[1].lower()
                for term in positive_terms
            )
            and _HAS_NUMBER.search(item[1])
            and item[2] > 0
        ]
    else:
        qualifying = [
            item for item in scored
            if item[2] >= 2.0
        ]

    if not qualifying:
        return ""

    selected = []
    used_chars = 0

    for index, line, score in qualifying:
        if len(selected) >= _MAX_EVIDENCE_LINES:
            break

        if used_chars + len(line) > max_chars:
            continue

        normalised = _WHITESPACE_RE.sub(
            " ", line.lower()
        ).strip()

        if any(
            normalised == _WHITESPACE_RE.sub(
                " ", existing.lower()
            ).strip()
            for existing in selected
        ):
            continue

        selected.append(line)
        used_chars += len(line) + 1

    selected.sort(
        key=lambda line: next(
            (
                index
                for index, original in enumerate(lines)
                if original == line
            ),
            0,
        )
    )

    return "\n".join(selected)


# ---------------------------------------------------------------------
# Citation formatting
# ---------------------------------------------------------------------

def _format_citation(chunk: RetrievedChunk) -> str:
    """Format a source citation using preserved document metadata."""
    meta = chunk.raw_metadata or {}

    document_id = (
        chunk.document_id
        or meta.get("document_id", "")
    )

    page = (
        chunk.page_number
        or meta.get("page_number")
    )

    filename = (
        meta.get("original_filename")
        or meta.get("filename")
        or ""
    )

    label = filename or (
        document_id[:8] + "..."
        if len(document_id) > 8
        else document_id
    )

    if label and page:
        return f"[{label}, p.{page}]"

    if label:
        return f"[{label}]"

    return ""


# ---------------------------------------------------------------------
# Financial table interpretation
# ---------------------------------------------------------------------

def _statement_type(text: str) -> str:
    """Identify standalone/consolidated P&L and balance-sheet evidence."""
    lower = (text or "").lower()

    standalone_markers = (
        "standalone statement of profit and loss",
        "standalone balance sheet",
        "standalone balance sheets",
    )
    consolidated_markers = (
        "consolidated statement of profit and loss",
        "consolidated balance sheet",
        "consolidated balance sheets",
    )

    has_standalone = any(
        marker in lower for marker in standalone_markers
    )
    has_consolidated = any(
        marker in lower for marker in consolidated_markers
    )

    if has_standalone and has_consolidated:
        return "combined"
    if has_consolidated:
        return "consolidated"
    if has_standalone:
        return "standalone"

    # Retain compatibility with older extracted table headings.
    if "standalone" in lower and "consolidated" in lower:
        return "combined"

    return "unknown"


def _requested_basis(question: str) -> Optional[str]:
    """Return an explicitly requested reporting basis."""
    lower = (question or "").lower()

    if "consolidated" in lower:
        return "consolidated"

    if "standalone" in lower:
        return "standalone"

    return None


def _target_row_labels(concept: str) -> Tuple[str, ...]:
    """Return preferred row labels for the requested concept."""
    if concept == "revenue":
        return (
            "revenue from operations",
            "total revenue",
        )

    if concept == "expenses":
        return (
            "total expenses",
            "total expenditure",
        )

    if concept == "net_profit":
        return (
            "profit after tax",
            "profit for the year",
            "profit for the period",
            "net profit",
            "profit attributable",
        )

    if concept == "total_assets":
        return ("total assets",)

    if concept == "liabilities":
        return ("total liabilities",)

    return ()


def _row_values(line: str, label: str) -> List[str]:
    """Extract numeric values occurring after a financial row label."""
    match = re.search(
        re.escape(label),
        line,
        re.IGNORECASE,
    )

    if not match:
        return []

    remainder = line[match.end():]

    return _NUMBER_TOKEN_RE.findall(remainder)


def _select_year_value(
    values: List[str],
    statement_type: str,
    requested_year: Optional[int],
    header_years: List[int],
    requested_basis: Optional[str] = None,
) -> Optional[str]:
    """Select a financial value using year and reporting-basis context."""
    if not values or not requested_year:
        return None

    years = list(dict.fromkeys(header_years))

    if requested_year in years:
        year_position = years.index(requested_year)

        if statement_type in {"consolidated", "standalone"}:
            offset = len(values) - len(years)
            index = offset + year_position

            if offset >= 0 and index < len(values):
                return values[index]

        if statement_type == "combined":
            group_start = 3 if requested_basis == "consolidated" else 0

            if requested_basis not in {"consolidated", "standalone"}:
                return None

            if len(values) == 6 and year_position < 2:
                return values[group_start + year_position]

            if len(values) == 8 and year_position < 2:
                return values[group_start + year_position * 2]

        return None

    # Fallback for statement chunks where the table header was not
    # retrieved. Treat two numeric columns as current year, prior year.
    # A leading note number is supported for a three-token row.
    if not years and statement_type in {"consolidated", "standalone"}:
        if len(values) == 2:
            return values[0]

        if len(values) == 3:
            return values[1]

    return None


def _header_years(lines: List[str]) -> List[int]:
    """Extract fiscal years from nearby table-header lines."""
    years = []

    for line in lines:
        found = re.findall(
            r"\b(?:FY\s*)?(20\d{2})\b",
            line or "",
            re.IGNORECASE,
        )
        years.extend(int(year) for year in found)

    return years


def _financial_candidates(
    chunks: List[RetrievedChunk],
    concept: str,
    requested_year: Optional[int] = None,
    requested_basis: Optional[str] = None,
) -> List[dict]:
    """Extract financial values, including tables with split row/value lines."""
    labels = _target_row_labels(concept)
    candidates = []

    for chunk in chunks:
        text = chunk.text or ""
        basis = _statement_type(text)

        if basis not in {"consolidated", "combined", "standalone"}:
            continue

        lines = _extract_lines(text)

        for index, line in enumerate(lines):
            if re.search(r"\byear\s+ended\b", line, re.IGNORECASE):
                continue

            matched_label = next(
                (
                    label for label in labels
                    if re.search(
                        re.escape(label), line, re.IGNORECASE
                    )
                ),
                None,
            )

            if not matched_label:
                continue

            # First try the existing same-line table parser.
            values = _row_values(line, matched_label)
            evidence_lines = [line]

            # Some PDF extractors put the row label and its figures
            # on separate lines. Read a small window after the label.
            if not values:
                collected = []

                for following in lines[index + 1:index + 7]:
                    # Stop at the next financial row, so values from
                    # another metric cannot be accidentally attached.
                    next_row = any(
                        re.search(
                            re.escape(row_label),
                            following,
                            re.IGNORECASE,
                        )
                        for row_label in _ROW_LABELS
                    )
                    if next_row:
                        break

                    # Date headings are context, not financial values.
                    if re.search(
                        r"\b(?:January|February|March|April|May|June|"
                        r"July|August|September|October|November|December)\b",
                        following,
                        re.IGNORECASE,
                    ):
                        evidence_lines.append(following)
                        continue

                    tokens = _NUMBER_TOKEN_RE.findall(following)
                    tokens = [
                        token for token in tokens
                        if not (
                            token.isdigit()
                            and 1900 <= int(token) <= 2100
                        )
                    ]

                    if tokens:
                        collected.extend(tokens)
                        evidence_lines.append(following)

                    if len(collected) >= 8:
                        break

                values = collected

            if not values:
                continue

            # The year headings are normally above the row. Use a
            # wider window because balance-sheet tables can be long.
            nearby_header = lines[max(0, index - 20):index]
            years = _header_years(nearby_header)

            value = _select_year_value(
                values,
                basis,
                requested_year,
                years,
                requested_basis,
            )

            if not value:
                continue

            evidence_line = " ".join(evidence_lines)

            candidates.append({
                "value": value,
                "line": evidence_line,
                "label": matched_label,
                "basis": basis,
                "chunk": chunk,
                "page": chunk.page_number,
                "score": _score_line(
                    evidence_line,
                    concept,
                    set(),
                    "",
                ),
            })

    return candidates


def _financial_answer(
    chunks: List[RetrievedChunk],
    question: str,
) -> Optional[str]:
    """
    Build a structured financial answer when reporting basis is explicit.

    Returns None when the evidence does not provide a reliable
    table layout or reporting-basis match.
    """
    concept = _detect_concept(question)
    requested_basis = _requested_basis(question)
    requested_year = _requested_year(question)

    if (
        concept not in {
            "revenue",
            "expenses",
            "net_profit",
            "total_assets",
            "liabilities",
        }
        or requested_basis is None
        or requested_year is None
    ):
        return None

    candidates = _financial_candidates(chunks, concept, requested_year, requested_basis)

    matching = [
    item for item in candidates
    if (
        item["basis"] == requested_basis
        or item["basis"] == "combined"
    )
]

    if not matching:
        if candidates:
            available = sorted({
                item["basis"]
                for item in candidates
            })
            return (
                f"No clear numerical answer is available for {requested_basis} "
                f"for FY{requested_year}. The retrieved evidence "
                f"contains only {', '.join(available)} figures."
            )

        labels = _target_row_labels(concept)

        standalone_evidence = any(
            _statement_type(chunk.text or "") == "standalone"
            and any(
                re.search(re.escape(label), line, re.IGNORECASE)
                and _HAS_NUMBER.search(line)
                for line in _extract_lines(chunk.text or "")
                for label in labels
            )
            for chunk in chunks
        )

        if requested_basis == "consolidated" and standalone_evidence:
            return (
                "No clear numerical answer is available for "
                f"consolidated FY{requested_year}. The retrieved "
                "evidence contains a standalone figure only, "
                "which has not been used as a consolidated result."
            )

        return None

    # Prefer a clearly labelled consolidated P&L over a combined
    # summary table. This matters when total expenses are presented
    # both with and without separately listed finance costs.
    matching.sort(
        key=lambda item: (
            3 if item["basis"] == "consolidated" else 2,
            item["score"],
            -(item["page"] or 0),
        ),
        reverse=True,
    )

    primary = matching[0]
    primary_chunk = primary["chunk"]

    citation = _format_citation(primary_chunk)

    value = primary["value"]

    unit = (
        " crore"
        if re.search(
            r"\b crore\b|₹\s*crore|in\s+`?\s*crore",
            primary_chunk.text or "",
            re.IGNORECASE,
        )
        else ""
    )

    answer = (
        f"The {requested_basis} {concept.replace('_', ' ')} "
        f"for FY{requested_year} is {value}{unit}."
    )

    if citation:
        answer += f" {citation}"

    # Preserve and explain a second valid total-expenses figure
    # when a combined summary table separately lists finance cost.
    if concept == "expenses" and requested_basis == "consolidated":
        alternatives = [
            item for item in matching
            if (
                item["basis"] == "combined"
                and item["value"] != primary["value"]
            )
        ]

        if alternatives:
            alternative = alternatives[0]
            alt_chunk = alternative["chunk"]

            finance_line = next(
                (
                    line
                    for line in _extract_lines(alt_chunk.text or "")
                    if re.search(r"\bfinance cost\b", line, re.IGNORECASE)
                    and _HAS_NUMBER.search(line)
                ),
                None,
            )

            alt_citation = _format_citation(alt_chunk)

            answer += (
                f" The summary table separately reports "
                f"{alternative['value']}{unit} for total expenses"
            )

            if finance_line:
                answer += (
                    f", with finance cost shown separately "
                    f"({finance_line})"
                )

            if alt_citation:
                answer += f" {alt_citation}"

            answer += "."

    return answer


# ---------------------------------------------------------------------
# Chunk ranking
# ---------------------------------------------------------------------

def _score_chunk(
    chunk: RetrievedChunk,
    question: str,
) -> float:
    """Rank a chunk by its strongest financial evidence line."""
    lines = _extract_lines(chunk.text or "")

    if not lines:
        return float("-inf")

    concept = _detect_concept(question)
    q_words = _question_words(question)

    return max(
        _score_line(line, concept, q_words, question)
        for line in lines
    )


def _answer_one(sq_result: SubQuestionResult) -> str:
    """Create one evidence-backed answer for a sub-question."""
    question = sq_result.sub_question.text
    chunks = list(sq_result.chunks or [])

    if not chunks:
        return (
            "No relevant information was found in the indexed "
            "documents for this question."
        )

    structured_answer = _financial_answer(
        chunks,
        question,
    )

    if structured_answer:
        return structured_answer

    ranked = sorted(
        chunks,
        key=lambda chunk: (
            _score_chunk(chunk, question),
            -(chunk.score if chunk.score is not None else float("inf")),
        ),
        reverse=True,
    )

    parts: List[str] = []
    seen_text = set()

    for chunk in ranked:
        if len(parts) >= _MAX_EVIDENCE_CHUNKS:
            break

        snippet = _best_lines(
            chunk.text or "",
            question,
            _MAX_CHUNK_CHARS,
        )

        if not snippet:
            continue

        normalised = _WHITESPACE_RE.sub(
            " ", snippet.lower()
        ).strip()

        if not normalised or normalised in seen_text:
            continue

        seen_text.add(normalised)

        citation = _format_citation(chunk)

        if citation:
            snippet = f"{snippet} {citation}"

        parts.append(snippet)

    if not parts:
        return (
            "The retrieved documents do not contain a clear "
            "numerical answer to this question."
        )

    return "\n\n".join(parts)


# ---------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------

def synthesise_answer(result: ResearchResult) -> ResearchResult:
    """
    Populate sub-question answers and the combined final answer.

    Does not call external services, the database or the retriever.
    """
    logger.info(
        "[synthesiser] Synthesising %d sub-question(s)",
        len(result.sub_results),
    )

    sub_answers: List[str] = []

    for sub_result in result.sub_results:
        answer = _answer_one(sub_result)
        sub_result.answer = answer
        sub_answers.append(answer)

    no_evidence_markers = (
        "No relevant information was found",
        "The retrieved documents do not contain",
    )

    if not sub_answers:
        result.final_answer = (
            "No documents are indexed yet. "
            "Upload and index a document first, then ask your question."
        )

    elif all(
        any(marker in answer for marker in no_evidence_markers)
        for answer in sub_answers
    ):
        result.final_answer = (
            "No relevant information was found in the indexed documents. "
            "Try uploading a document that contains the requested data."
        )

    elif len(sub_answers) == 1:
        result.final_answer = sub_answers[0]

    else:
        sections = []

        for index, sub_result in enumerate(
            result.sub_results,
            start=1,
        ):
            sections.append(
                f"{index}. {sub_result.sub_question.text}\n"
                f"{sub_result.answer or ''}"
            )

        result.final_answer = "\n\n".join(sections)

    logger.info(
        "[synthesiser] Final answer length: %d",
        len(result.final_answer or ""),
    )

    return result



# FIN SIGHT SAFE SPLIT TABLE FALLBACK V1
# Conservative support for PDF extractors that place row labels and
# numeric values in separate text blocks.

_SPLIT_TABLE_LABELS = (
    "cash and cash equivalents",
    "marketable securities",
    "accounts receivable",
    "accounts payable",
    "inventories",
    "property and equipment",
    "operating lease assets",
    "goodwill",
    "intangible assets",
    "total current assets",
    "total non-current assets",
    "total assets",
    "total current liabilities",
    "total non-current liabilities",
    "total liabilities",
    "total stockholders equity",
    "total shareholders equity",
    "total equity",
    "long-term debt",
    "short-term debt",
    "total revenue",
    "net sales",
    "revenue from operations",
    "total expenses",
    "profit after tax",
    "net income",
    "net profit",
)

def _split_table_financial_candidates(
    chunks,
    concept,
    requested_year,
    requested_basis,
):
    labels = _target_row_labels(concept)

    if not labels or not requested_year:
        return []

    output = []

    for chunk in chunks:
        text = chunk.text or ""
        basis = _statement_type(text)

        if basis not in {"consolidated", "standalone"}:
            continue

        lines = _extract_lines(text)

        # The table must explicitly contain the requested year.
        years = _header_years(lines)

        if requested_year not in years:
            continue

        # Identify a clean label block and a clean numeric block.
        label_rows = []

        for index, line in enumerate(lines):
            lower = line.lower().strip()

            if not lower:
                continue

            if re.search(r"\b20\d{2}\b", lower):
                continue

            if re.search(
                r"\b(?:january|february|march|april|may|june|july|"
                r"august|september|october|november|december)\b",
                lower,
            ):
                continue

            matched = next(
                (
                    item for item in _SPLIT_TABLE_LABELS
                    if re.search(
                        r"(?<![a-z])" + re.escape(item) + r"(?![a-z])",
                        lower,
                    )
                ),
                None,
            )

            if matched:
                label_rows.append((index, matched, line))

        if not label_rows:
            continue

        # Numeric-only rows are accepted; prose and footnotes are rejected.
        numeric_rows = []

        for line in lines:
            tokens = _NUMBER_TOKEN_RE.findall(line)

            if not tokens:
                continue

            cleaned = _NUMBER_TOKEN_RE.sub("", line)
            cleaned = re.sub(
                r"[$₹€£,\s;|§*()\[\].:%\-–—]",
                "",
                cleaned,
            )

            if cleaned:
                continue

            tokens = [
                token for token in tokens
                if not (
                    token.isdigit()
                    and 1900 <= int(token) <= 2100
                )
            ]

            if tokens:
                numeric_rows.append((line, tokens))

        # Exact row count is mandatory. No fuzzy positional guessing.
        if len(numeric_rows) != len(label_rows):
            continue

        target_positions = []

        for position, (_, row_label, _) in enumerate(label_rows):
            if any(
                re.search(
                    r"(?<![a-z])" + re.escape(target) + r"(?![a-z])",
                    row_label,
                )
                for target in labels
            ):
                target_positions.append(position)

        if not target_positions:
            continue

        # Prefer the most exact requested label.
        target_position = target_positions[0]

        label_index, row_label, label_line = label_rows[target_position]
        numeric_line, values = numeric_rows[target_position]

        value = _select_year_value(
            values,
            basis,
            requested_year,
            years,
            requested_basis,
        )

        if not value:
            continue

        output.append({
            "value": value,
            "line": label_line + " " + numeric_line,
            "label": row_label,
            "basis": basis,
            "chunk": chunk,
            "page": chunk.page_number,
            "score": 20.0,
        })

    return output


_previous_financial_candidates = _financial_candidates

def _financial_candidates(
    chunks,
    concept,
    requested_year=None,
    requested_basis=None,
):
    existing = _previous_financial_candidates(
        chunks,
        concept,
        requested_year,
        requested_basis,
    )

    if existing:
        return existing

    return _split_table_financial_candidates(
        chunks,
        concept,
        requested_year,
        requested_basis,
    )



# RESEARCH_AGENT_QUALITY_FIXES_V2
# Deterministic financial-table and qualitative evidence improvements.

_original_statement_type_v2 = _statement_type
_original_financial_candidates_v2 = _financial_candidates
_original_answer_one_v2 = _answer_one
_original_financial_answer_v2 = _financial_answer


def _statement_type(text: str) -> str:
    lower = (text or "").lower()

    consolidated = any(term in lower for term in (
        "consolidated statement of profit",
        "consolidated statements of operations",
        "consolidated statements of income",
        "consolidated balance sheet",
        "consolidated balance sheets",
        "consolidated statements of cash flows",
    ))

    standalone = any(term in lower for term in (
        "standalone statement of profit",
        "standalone statements of operations",
        "standalone statements of income",
        "standalone balance sheet",
        "standalone balance sheets",
    ))

    if consolidated and standalone:
        return "combined"
    if consolidated:
        return "consolidated"
    if standalone:
        return "standalone"

    return _original_statement_type_v2(text)


def _target_row_labels(concept: str) -> Tuple[str, ...]:
    mapping = {
        "revenue": (
            "revenue from operations",
            "total revenues",
            "total revenue",
            "net sales",
            "revenue",
        ),
        "expenses": (
            "total expenses",
            "total expenditure",
            "total operating expenses",
        ),
        "net_profit": (
            "profit after tax",
            "net income",
            "net profit",
            "profit for the year",
            "profit for the period",
            "profit attributable",
        ),
        "total_assets": ("total assets",),
        "liabilities": ("total liabilities",),
    }
    return mapping.get(concept, ())


def _clean_numeric_tokens(line: str) -> List[str]:
    tokens = _NUMBER_TOKEN_RE.findall(line or "")
    return [
        token for token in tokens
        if not (
            token.isdigit()
            and 1900 <= int(token) <= 2100
        )
    ]


def _strict_year_value(
    values: List[str],
    basis: str,
    requested_year: Optional[int],
    years: List[int],
    requested_basis: Optional[str],
) -> Optional[str]:
    if not requested_year or not values:
        return None

    years = list(dict.fromkeys(years))

    if requested_year not in years:
        return None

    position = years.index(requested_year)

    # A normal consolidated/standalone statement has one value per year.
    if basis in {"consolidated", "standalone"}:
        if len(values) == len(years):
            return values[position]

        # Some extracted tables contain a note number before the values.
        if len(values) == len(years) + 1:
            return values[position + 1]

        return None

    # Combined tables are accepted only when their layout is unambiguous.
    if basis == "combined":
        if requested_basis not in {"consolidated", "standalone"}:
            return None

        if len(years) == 2 and len(values) == 4:
            start = 0 if requested_basis == "standalone" else 2
            return values[start + position]

        if len(years) == 2 and len(values) == 6:
            start = 0 if requested_basis == "standalone" else 3
            return values[start + position]

    return None


def _financial_candidates(
    chunks: List[RetrievedChunk],
    concept: str,
    requested_year: Optional[int] = None,
    requested_basis: Optional[str] = None,
) -> List[dict]:
    labels = _target_row_labels(concept)
    candidates = []

    if not labels or not requested_year:
        return candidates

    for chunk in chunks:
        text = chunk.text or ""
        basis = _statement_type(text)

        if basis not in {"consolidated", "standalone", "combined"}:
            continue

        lines = _extract_lines(text)
        all_years = list(dict.fromkeys(_header_years(lines)))

        if requested_year not in all_years:
            continue

        # First: normal same-line financial rows.
        for index, line in enumerate(lines):
            matched = next(
                (
                    label for label in labels
                    if re.search(
                        r"(?<![a-z])" + re.escape(label) + r"(?![a-z])",
                        line,
                        re.IGNORECASE,
                    )
                ),
                None,
            )

            if not matched:
                continue

            values = _row_values(line, matched)

            if not values:
                continue

            header = lines[max(0, index - 25):index]
            years = list(dict.fromkeys(_header_years(header)))

            if requested_year not in years:
                years = all_years

            value = _strict_year_value(
                values, basis, requested_year, years, requested_basis
            )

            if value:
                candidates.append({
                    "value": value,
                    "line": line,
                    "label": matched,
                    "basis": basis,
                    "chunk": chunk,
                    "page": chunk.page_number,
                    "score": 30.0,
                })

        # Second: detached PDF table layout.
        # Pair rows only when the entire label and numeric blocks have
        # exactly the same number of entries. Otherwise reject the guess.
        label_rows = []

        for index, line in enumerate(lines):
            lower = line.lower().strip()

            if not lower or re.search(r"\b20\d{2}\b", lower):
                continue

            matched = next(
                (
                    label for label in labels
                    if re.fullmatch(
                        r"[\s$₹€£*()\-]*" + re.escape(label) +
                        r"[\s$₹€£*():\-]*",
                        lower,
                    )
                ),
                None,
            )

            if matched:
                label_rows.append((index, matched, line))

        numeric_rows = []

        for line in lines:
            tokens = _clean_numeric_tokens(line)
            if not tokens:
                continue

            residue = _NUMBER_TOKEN_RE.sub("", line)
            residue = re.sub(
                r"[$₹€£,\s;|§*()\[\].:%\-–—]",
                "",
                residue,
            )

            if not residue:
                numeric_rows.append((line, tokens))

        if not label_rows or len(label_rows) != len(numeric_rows):
            continue

        for position, (label_index, label, label_line) in enumerate(label_rows):
            numeric_line, values = numeric_rows[position]

            value = _strict_year_value(
                values,
                basis,
                requested_year,
                all_years,
                requested_basis,
            )

            if not value:
                continue

            candidates.append({
                "value": value,
                "line": label_line + " " + numeric_line,
                "label": label,
                "basis": basis,
                "chunk": chunk,
                "page": chunk.page_number,
                "score": 25.0,
            })

    # Remove duplicate evidence for the same page/value.
    unique = []
    seen = set()

    for item in candidates:
        key = (
            item["basis"],
            item["value"],
            item["page"],
            item["label"],
        )
        if key not in seen:
            seen.add(key)
            unique.append(item)

    return unique


def _financial_answer(
    chunks: List[RetrievedChunk],
    question: str,
) -> Optional[str]:
    concept = _detect_concept(question)
    basis = _requested_basis(question)
    year = _requested_year(question)

    if (
        concept not in {
            "revenue", "expenses", "net_profit",
            "total_assets", "liabilities",
        }
        or basis is None
        or year is None
    ):
        return None

    candidates = _financial_candidates(
        chunks, concept, year, basis
    )

    matching = [
        item for item in candidates
        if item["basis"] == basis
        or item["basis"] == "combined"
    ]

    if not matching:
        return (
            f"No verified {basis} {concept.replace('_', ' ')} "
            f"figure for FY{year} was found in the retrieved evidence. "
            "Figures from another year or reporting basis were not substituted."
        )

    matching.sort(
        key=lambda item: (
            2 if item["basis"] == basis else 1,
            item["score"],
        ),
        reverse=True,
    )

    primary = matching[0]
    chunk_text = primary["chunk"].text or ""

    unit = ""
    lower = chunk_text.lower()

    if re.search(r"\bin\s+millions?\b", lower):
        unit = " million"
    elif re.search(r"\bin\s+billions?\b", lower):
        unit = " billion"
    elif re.search(r"\bin\s+crores?\b|₹\s*crore", lower):
        unit = " crore"
    elif re.search(r"\bin\s+lakhs?\b", lower):
        unit = " lakh"

    citation = _format_citation(primary["chunk"])

    answer = (
        f"The {basis} {concept.replace('_', ' ')} "
        f"for FY{year} is {primary['value']}{unit}."
    )

    if citation:
        answer += f" {citation}"

    return answer


def _qualitative_paragraphs(text: str) -> List[str]:
    raw = (text or "").replace("\r", "\n")
    paragraphs = [
        _WHITESPACE_RE.sub(" ", part).strip()
        for part in re.split(r"\n\s*\n", raw)
        if part.strip()
    ]

    # PDF extraction sometimes removes paragraph boundaries.
    if len(paragraphs) <= 1:
        lines = [
            _WHITESPACE_RE.sub(" ", line).strip()
            for line in raw.splitlines()
            if line.strip()
        ]
        paragraphs = [
            " ".join(lines[i:i + 3])
            for i in range(0, len(lines), 3)
        ]

    return [
        p for p in paragraphs
        if len(p) >= 55
        and not re.fullmatch(r"[\d\s|.,:;()\-]+", p)
    ]


def _qualitative_answer(chunks: List[RetrievedChunk], question: str) -> Optional[str]:
    q = question.lower()

    if any(word in q for word in ("risk", "threat", "challenge", "uncertaint")):
        positive = (
            "risk", "risks", "threat", "cybersecurity", "cyber security",
            "competition", "regulatory", "regulation", "privacy",
            "data protection", "economic conditions", "supply chain",
            "geopolitical", "litigation", "compliance",
        )
        negative = ("table of contents", "contents", "page number")
    elif any(word in q for word in ("strateg", "growth", "priority", "priorities")):
        positive = (
            "strategy", "strategic", "growth", "investment",
            "innovation", "artificial intelligence", "cloud",
            "digital", "customer", "expansion", "market",
            "productivity", "platform", "transformation",
        )
        negative = ("table of contents", "contents", "page number")
    else:
        return None

    evidence = []

    for chunk in chunks:
        for paragraph in _qualitative_paragraphs(chunk.text or ""):
            lower = paragraph.lower()

            if any(term in lower for term in negative):
                continue

            score = sum(2 for term in positive if term in lower)

            if len(paragraph) < 100:
                score -= 2

            if score > 0:
                evidence.append((score, paragraph, chunk))

    evidence.sort(key=lambda item: item[0], reverse=True)

    selected = []
    seen = set()

    for score, paragraph, chunk in evidence:
        normal = paragraph.lower()

        if normal in seen:
            continue

        seen.add(normal)
        citation = _format_citation(chunk)
        selected.append(
            paragraph[:900] + (f" {citation}" if citation else "")
        )

        if len(selected) == 3:
            break

    if not selected:
        return None

    heading = (
        "The annual report describes these business risks:"
        if positive[0] == "risk"
        else "The annual report describes these strategic and growth priorities:"
    )

    return heading + "\n\n" + "\n\n".join(
        f"- {item}" for item in selected
    )


def _answer_one(sq_result: SubQuestionResult) -> str:
    question = sq_result.sub_question.text
    chunks = list(sq_result.chunks or [])

    if not chunks:
        return (
            "No relevant information was found in the indexed "
            "documents for this question."
        )

    financial = _financial_answer(chunks, question)

    if financial:
        return financial

    qualitative = _qualitative_answer(chunks, question)

    if qualitative:
        return qualitative

    return _original_answer_one_v2(sq_result)



# ---------------------------------------------------------------------
# RESEARCH_AGENT_QUALITY_FIXES_V3
# Strict local year mapping and improved qualitative evidence selection.
# This intentionally replaces the V2 public function implementations.
# ---------------------------------------------------------------------

def _financial_candidates(
    chunks: List[RetrievedChunk],
    concept: str,
    requested_year: Optional[int] = None,
    requested_basis: Optional[str] = None,
) -> List[dict]:
    """
    Return only financial values whose year can be mapped from the
    local table header. Never fall back to unrelated years elsewhere
    in the retrieved chunk and never call the older permissive parser.
    """
    labels = _target_row_labels(concept)

    if not labels or not requested_year or requested_basis is None:
        return []

    candidates = []

    for chunk in chunks:
        text = chunk.text or ""
        basis = _statement_type(text)

        if basis not in {"consolidated", "standalone", "combined"}:
            continue

        lines = _extract_lines(text)

        if not lines:
            continue

        # Same-line financial rows: year headings must be near and
        # before the row. A year elsewhere in the chunk is not enough.
        for index, line in enumerate(lines):
            matched = next(
                (
                    label for label in labels
                    if re.search(
                        r"(?<![a-z])" + re.escape(label) + r"(?![a-z])",
                        line,
                        re.IGNORECASE,
                    )
                ),
                None,
            )

            if not matched:
                continue

            match = re.search(
                r"(?<![a-z])" + re.escape(matched) + r"(?![a-z])",
                line,
                re.IGNORECASE,
            )

            if not match:
                continue

            # Use only the local header, not years elsewhere in the chunk.
            header_start = max(0, index - 25)
            local_header = lines[header_start:index]
            local_years = list(dict.fromkeys(_header_years(local_header)))

            if requested_year not in local_years:
                continue

            value_text = line[match.end():]
            values = _clean_numeric_tokens(value_text)

            if not values:
                continue

            value = _strict_year_value(
                values,
                basis,
                requested_year,
                local_years,
                requested_basis,
            )

            if value is None:
                continue

            candidates.append({
                "value": value,
                "line": line,
                "label": matched,
                "basis": basis,
                "chunk": chunk,
                "page": chunk.page_number,
                "score": 40.0,
            })

        # Detached PDF table layout: labels and values are in separate
        # blocks. Accept only exact label/value row-count alignment.
        label_rows = []

        for index, line in enumerate(lines):
            lower = line.lower().strip()

            if not lower or re.search(r"\b20\d{2}\b", lower):
                continue

            matched = next(
                (
                    label for label in _SPLIT_TABLE_LABELS
                    if re.fullmatch(
                        r"[\s$₹€£*()\-]*" + re.escape(label) +
                        r"[\s$₹€£*():\-]*",
                        lower,
                    )
                ),
                None,
            )

            if matched:
                label_rows.append((index, matched, line))

        if not label_rows:
            continue

        first_label_index = label_rows[0][0]
        table_header = lines[max(0, first_label_index - 25):first_label_index]
        table_years = list(dict.fromkeys(_header_years(table_header)))

        if requested_year not in table_years:
            continue

        last_label_index = label_rows[-1][0]
        numeric_rows = []

        for line in lines[last_label_index + 1:]:
            tokens = _clean_numeric_tokens(line)

            if not tokens:
                continue

            residue = _NUMBER_TOKEN_RE.sub("", line)
            residue = re.sub(
                r"[$₹€£,\s;|§*()\[\].:%\-–—]",
                "",
                residue,
            )

            if not residue:
                numeric_rows.append((line, tokens))

        if len(numeric_rows) != len(label_rows):
            continue

        for position, (_, row_label, label_line) in enumerate(label_rows):
            if not any(
                re.search(
                    r"(?<![a-z])" + re.escape(target) + r"(?![a-z])",
                    row_label,
                    re.IGNORECASE,
                )
                for target in labels
            ):
                continue

            numeric_line, values = numeric_rows[position]

            value = _strict_year_value(
                values,
                basis,
                requested_year,
                table_years,
                requested_basis,
            )

            if value is None:
                continue

            candidates.append({
                "value": value,
                "line": label_line + " " + numeric_line,
                "label": row_label,
                "basis": basis,
                "chunk": chunk,
                "page": chunk.page_number,
                "score": 30.0,
            })

    # Deduplicate repeated evidence without merging different bases.
    unique = []
    seen = set()

    for item in candidates:
        key = (
            item["basis"],
            item["value"],
            item["page"],
            item["label"],
        )

        if key not in seen:
            seen.add(key)
            unique.append(item)

    return unique


def _financial_answer(
    chunks: List[RetrievedChunk],
    question: str,
) -> Optional[str]:
    """Answer a financial question only when year and basis are verified."""
    concept = _detect_concept(question)
    basis = _requested_basis(question)
    year = _requested_year(question)

    if (
        concept not in {
            "revenue",
            "expenses",
            "net_profit",
            "total_assets",
            "liabilities",
        }
        or basis is None
        or year is None
    ):
        return None

    candidates = _financial_candidates(
        chunks,
        concept,
        year,
        basis,
    )

    matching = [
        item for item in candidates
        if item["basis"] == basis or item["basis"] == "combined"
    ]

    if not matching:
        return (
            f"No verified {basis} {concept.replace('_', ' ')} "
            f"figure for FY{year} was found in the retrieved evidence. "
            "A figure from another year or reporting basis was not substituted."
        )

    matching.sort(
        key=lambda item: (
            2 if item["basis"] == basis else 1,
            item["score"],
        ),
        reverse=True,
    )

    primary = matching[0]
    chunk_text = primary["chunk"].text or ""
    lower = chunk_text.lower()

    unit = ""

    if re.search(r"\bin\s+millions?\b|\$\s*in\s+millions?\b", lower):
        unit = " million"
    elif re.search(r"\bin\s+billions?\b|\$\s*in\s+billions?\b", lower):
        unit = " billion"
    elif re.search(r"\bin\s+thousands?\b|\$\s*in\s+thousands?\b", lower):
        unit = " thousand"
    elif re.search(r"\bin\s+crores?\b|₹\s*crore", lower):
        unit = " crore"
    elif re.search(r"\bin\s+lakhs?\b|₹\s* lakh", lower):
        unit = " lakh"

    citation = _format_citation(primary["chunk"])

    answer = (
        f"The {basis} {concept.replace('_', ' ')} "
        f"for FY{year} is {primary['value']}{unit}."
    )

    if citation:
        answer += f" {citation}"

    return answer


def _qualitative_answer(
    chunks: List[RetrievedChunk],
    question: str,
) -> Optional[str]:
    """
    Select risk or strategy paragraphs using topic-specific evidence.
    Generic keyword matches alone are not sufficient.
    """
    q = (question or "").lower()

    is_risk = any(
        term in q
        for term in ("risk", "threat", "challenge", "uncertaint")
    )

    is_strategy = any(
        term in q
        for term in ("strateg", "growth", "priority", "priorities")
    )

    if not is_risk and not is_strategy:
        return None

    if is_risk:
        groups = (
            ("risk", ("risk", "risks", "threat", "uncertainty")),
            ("cyber", ("cybersecurity", "cyber security", "data breach", "data protection")),
            ("competition", ("competition", "competitive pressure", "competitor")),
            ("regulation", ("regulatory", "regulation", "compliance", "litigation")),
            ("operations", ("supply chain", "operational disruption", "geopolitical")),
            ("economy", ("economic conditions", "inflation", "interest rates", "market volatility")),
        )
        heading = "The annual report describes these business risks:"
    else:
        groups = (
            ("strategy", ("strategy", "strategic", "strategic priorities")),
            ("growth", ("growth", "expansion", "market opportunity")),
            ("investment", ("investment", "investing", "capital expenditure")),
            ("innovation", ("innovation", "research and development", "new products")),
            ("technology", ("artificial intelligence", "technology", "cloud", "digital")),
            ("customer", ("customer experience", "customer satisfaction", "customer engagement")),
            ("efficiency", ("productivity", "automation", "operational efficiency")),
        )
        heading = "The annual report describes these strategic and growth priorities:"

    evidence = []

    for chunk in chunks:
        for paragraph in _qualitative_paragraphs(chunk.text or ""):
            lower = paragraph.lower()

            if any(
                phrase in lower
                for phrase in (
                    "table of contents",
                    "forward-looking statements",
                    "this page intentionally left blank",
                )
            ):
                continue

            matched_groups = [
                group_name
                for group_name, terms in groups
                if any(term in lower for term in terms)
            ]

            # Require an explicit topic anchor, or multiple independent
            # supporting themes. This rejects weak incidental matches.
            if is_risk:
                has_anchor = any(
                    term in lower
                    for term in ("risk", "risks", "threat", "uncertainty")
                )
                if not has_anchor and len(matched_groups) < 2:
                    continue
            else:
                has_anchor = any(
                    term in lower
                    for term in ("strategy", "strategic", "growth priorities")
                )
                if not has_anchor and len(matched_groups) < 2:
                    continue

            score = len(matched_groups) * 2

            if has_anchor:
                score += 3

            if len(paragraph) < 100:
                score -= 1

            if score > 0:
                evidence.append((score, paragraph, chunk))

    evidence.sort(key=lambda item: item[0], reverse=True)

    selected = []
    seen = set()

    for score, paragraph, chunk in evidence:
        normalised = _WHITESPACE_RE.sub(" ", paragraph.lower()).strip()

        if normalised in seen:
            continue

        seen.add(normalised)
        citation = _format_citation(chunk)
        excerpt = paragraph[:850].strip()

        if citation:
            excerpt += f" {citation}"

        selected.append(excerpt)

        if len(selected) == 3:
            break

    if not selected:
        return None

    return heading + "\n\n" + "\n\n".join(
        f"- {item}" for item in selected
    )


def _answer_one(sq_result: SubQuestionResult) -> str:
    """Use verified financial or topic-specific evidence before generic fallback."""
    question = sq_result.sub_question.text
    chunks = list(sq_result.chunks or [])

    if not chunks:
        return (
            "No relevant information was found in the indexed "
            "documents for this question."
        )

    financial = _financial_answer(chunks, question)

    if financial:
        return financial

    qualitative = _qualitative_answer(chunks, question)

    if qualitative:
        return qualitative

    return _original_answer_one_v2(sq_result)

# End of V3 quality overrides.


# Install Research Agent V4 quality overrides
from .synthesiser_v4 import install as _install_synthesiser_v4
_install_synthesiser_v4(globals())
