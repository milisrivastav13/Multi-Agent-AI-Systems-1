"""
Financial Extraction Agent.

Extracts financial metrics from parsed financial documents.
Preserves consolidated and standalone statement results separately, keeps
source citations, and avoids mixing currencies, periods, or statement bases
in derived calculations.
"""

from __future__ import annotations

import logging
import re
from dataclasses import fields
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from backend.document_agent.extractors import extract_text

from .models import (
    ExtractionResult,
    FinancialMetric,
    FinancialRatios,
    RevenueTrend,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------
# REGEX
# ---------------------------------------------------------------------

_NUMBER_TOKEN = re.compile(
    r"""
    (?<![A-Za-z0-9])
    \(?\s*
    -?
    (?:
        ₹|Rs\.?|INR|\$|USD
    )?
    \s*
    (?:
        (?:\d{1,3}(?:,\s?\d{3})+|\d{1,2}(?:,\s?\d{2})*,\s?\d{3})(?:\.\d+)?
        |
        \d+(?:\.\d+)?
    )
    \s*\)?
    """,
    re.IGNORECASE | re.VERBOSE,
)

_YEAR_TOKEN = re.compile(r"\b(20\d{2})\b")

_LEGAL_NAME = re.compile(
    r"\b[A-Z][A-Za-z0-9&.,'()\- ]{1,90}?"
    r"(?:Private\s+Limited|Pvt\.?\s+Ltd\.?|Pte\.?\s+Ltd\.?|"
    r"Limited|Ltd\.?|(?<![A-Za-z])Inc\.?|Incorporated|Corporation|Corp\.?|"
    r"LLC|LLP|PLC|GmbH|AG|S\.?A\.?)\b",
    re.IGNORECASE,
)

_METRIC_LABELS = {
    "revenue": [
        r"^\s*revenue\s+from\s+operations\b",
        r"^\s*total\s+revenues?\b",
        r"^\s*revenue\s+from\s+contracts\s+with\s+customers\b",
        r"^\s*operating\s+revenues?\b",
        r"^\s*total\s+net\s+sales\b",
        r"^\s*net\s+sales\b",
        r"^\s*total\s+sales\b",
        # Exclude legal/accounting references such as "Revenue Code of 1997"
        # and "revenue recognition"; these are not reported revenue values.
        r"^\s*revenue\b(?!\s+(?:code|recognition|standard|policy|accounting))",
        r"^\s*turnover\b",
        r"^\s*sales\b",
    ],
    "expenses": [
        r"^\s*total\s+expenses\b",
        r"^\s*total\s+operating\s+expenses\b",
        r"^\s*total\s+expenditure\b",
        r"^\s*operating\s+expenses\b",
        r"^\s*operating,?\s+selling,?\s+general\s+and\s+administrative\s+expenses\b",
        r"^\s*selling,?\s+general\s+and\s+administrative\s+expenses\b",
    ],
    "net_profit": [
        r"^\s*profit\s+after\s+tax\b",
        r"^\s*consolidated\s+net\s+income\b(?!\s+attributable)",
        r"^\s*net\s+income\b(?!\s+attributable)",
        r"^\s*net\s+profit\b(?!\s+before\s+tax\b)",
        r"^\s*profit\s+for\s+the\s+year\b",
        r"^\s*profit\s+for\s+the\s+period\b",
    ],
    "total_assets": [
        r"^\s*total\s+assets\b",
    ],
    "current_assets": [
        r"^\s*total\s+current\s+assets\b",
        r"^\s*current\s+assets\b",
    ],
    "liabilities": [
        # Only an explicit total is a valid direct Total Liabilities row.
        # Generic "Liabilities" labels also occur in note disclosures and
        # must not be mistaken for the balance-sheet aggregate.
        r"^\s*total\s+liabilities\b"
        r"(?!\s+and\s+(?:(?:stockholders|shareholders)"
        r"(?:['’]s?)?\s+)?equity\b)",
    ],
    "current_liabilities": [
        r"^\s*total\s+current\s+liabilities\b",
        r"^\s*current\s+liabilities\b",
    ],
    "shareholders_equity": [
        r"^\s*total\s+.*(?:shareholders|stockholders)"
        r"(?:['’]s?)?\s+equity\b",
        r"^\s*total\s+(?:shareholders|stockholders)"
        r"(?:['’]s?)?\s+equity\b",
        r"^\s*(?:shareholders|stockholders)"
        r"(?:['’]s?)?\s+equity\b",
        r"^\s*total\s+equity\b",
        r"^\s*equity\s+attributable\s+to\s+owners\b",
    ],
    "total_debt": [
        r"^\s*total\s+debt\b",
        r"^\s*total\s+borrowings\b",
        r"^\s*borrowings\b",
    ],
    "operating_income": [
        r"^\s*(?:consolidated\s+)?operating\s+income\b",
        r"^\s*income\s+from\s+operations\b",
    ],
    "depreciation_amortization": [
        r"^\s*(?:consolidated\s+)?depreciation\s+and\s+amortization\b",
        r"^\s*(?:consolidated\s+)?depreciation\s+&\s+amortization\b",
    ],
}

_BALANCE_FIELDS = {
    "total_assets",
    "current_assets",
    "liabilities",
    "current_liabilities",
    "shareholders_equity",
    "total_debt",
}

_INCOME_FIELDS = {
    "revenue",
    "expenses",
    "net_profit",
    "operating_income",
}


# ---------------------------------------------------------------------
# BASIC HELPERS
# ---------------------------------------------------------------------

def _page_text(page) -> str:
    return str(getattr(page, "text", "") or "")


def _page_number(page, fallback: int) -> int:
    value = getattr(page, "page_number", None)
    return int(value) if value is not None else fallback


def _normalize_text(value: str) -> str:
    value = value.replace("\u00a0", " ")
    value = value.replace("\u2019", "'")
    value = value.replace("\u2013", "-")
    value = value.replace("\u2014", "-")
    value = re.sub(r"[ \t]+", " ", value)
    return value.strip()


def _parse_number(raw: str) -> Optional[float]:
    if not raw:
        return None

    value = raw.strip()
    negative = value.startswith("(") and value.endswith(")")

    value = re.sub(r"[₹$]", "", value)
    value = re.sub(
        r"\b(?:INR|USD|Rs\.?)\b",
        "",
        value,
        flags=re.I,
    )
    value = value.replace("(", "").replace(")", "")
    value = value.replace(",", "")
    value = re.sub(r"\s+", "", value)

    try:
        number = float(value)
    except (TypeError, ValueError):
        return None

    return -number if negative else number


def _extract_numbers(text: str) -> List[float]:
    """
    Extract numeric tokens while retaining Indian and international
    comma-grouped amounts.
    """
    values = []

    for match in _NUMBER_TOKEN.finditer(text):
        raw = match.group(0).strip()

        if re.fullmatch(r"20\d{2}", raw):
            continue

        number = _parse_number(raw)

        if number is not None:
            values.append(number)

    return values


def _detect_unit(text: str) -> str:
    """Detect a locally stated currency and scale without mixing currencies."""
    sample = (text or "").lower()
    currency_evidence = set()
    if re.search(r"\binr\b|\brs\.?\b|₹|indian rupees?", sample):
        currency_evidence.add("INR")
    if re.search(r"\busd\b|\bus\$\b|\bu\.s\.\s+dollars?\b|united states dollars?", sample):
        currency_evidence.add("USD")
    if re.search(r"\bcad\b|canadian dollars?|c\$", sample):
        currency_evidence.add("CAD")
    if re.search(r"\baud\b|australian dollars?|a\$", sample):
        currency_evidence.add("AUD")
    if re.search(r"\beur\b|\beuros?\b|€", sample):
        currency_evidence.add("EUR")
    if re.search(r"\bgbp\b|pounds sterling|£", sample):
        currency_evidence.add("GBP")
    if re.search(r"\bjpy\b|japanese yen", sample):
        currency_evidence.add("JPY")
    if re.search(r"\bcny\b|rmb|renminbi|yuan|元", sample):
        currency_evidence.add("CNY")
    if re.search(r"\bchf\b|swiss francs?", sample):
        currency_evidence.add("CHF")
    if (
        "$" in sample
        or re.search(r"\bdollar amounts?\b", sample)
    ) and not currency_evidence.intersection({"CAD", "AUD"}):
        currency_evidence.add("USD")
    if len(currency_evidence) > 1:
        return "Unknown"
    currency = next(iter(currency_evidence)) if currency_evidence else None
    scale_patterns = (
        (r"\btrillions?\b|\btrn\b", "trillions"),
        (r"\bbillions?\b|\bbn\b", "billions"),
        (r"\bmillions?\b|\bmm\b", "millions"),
        (r"\bcrores?\b", "crores"),
        (r"\blakhs?\b", "lakhs"),
        (r"\bthousands?\b|\b000s?\b", "thousands"),
    )
    scale = next((name for pattern, name in scale_patterns if re.search(pattern, sample)), None)
    if scale:
        if currency is None:
            if scale in {"crores", "lakhs"}:
                currency = "INR"
            else:
                return "Unknown"
        return f"{currency} {scale}"
    return currency or "Unknown"


def _statement_heading_unit(page_text: str) -> str:
    """Read currency/scale from an explicit statement heading, not note text."""
    lines = (page_text or "").splitlines()[:60]
    for index, raw_line in enumerate(lines):
        line = _normalize_text(raw_line)
        if not line:
            continue
        # Unit declarations are usually printed in parentheses or use
        # "amounts/figures in". Inspect only a small adjacent header window.
        if not re.search(
            r"\b(?:amounts?|figures?|in|expressed)\b|[₹$€£]",
            line,
            re.I,
        ):
            continue
        context = " ".join(lines[max(0, index - 1):min(len(lines), index + 2)])
        unit = _detect_unit(context)
        if unit != "Unknown":
            return unit
    return "Unknown"


def _infer_document_currency(pages) -> Optional[str]:
    """Infer currency only when exactly one currency is explicitly evidenced."""
    evidence = set()
    for page in pages:
        detected = _detect_unit(_page_text(page))
        currency = _unit_currency(detected)
        if currency:
            evidence.add(currency)
    return next(iter(evidence)) if len(evidence) == 1 else None


def _unit_multiplier(unit: str) -> float:
    """Convert a stated amount to its currency's base units."""
    text = (unit or "").lower()
    for token, factor in (
        ("trillion", 1_000_000_000_000.0),
        ("billion", 1_000_000_000.0),
        ("million", 1_000_000.0),
        ("crore", 10_000_000.0),
        ("lakh", 100_000.0),
        ("thousand", 1_000.0),
    ):
        if token in text:
            return factor
    if text.strip() in {"inr", "usd", "eur", "gbp"}:
        return 1.0
    return 1.0


def _unit_currency(unit: Optional[str]) -> Optional[str]:
    text = (unit or "").upper()
    for currency in ("INR", "USD", "EUR", "GBP", "JPY", "CNY", "AUD", "CAD", "CHF"):
        if re.search(rf"\b{currency}\b", text):
            return currency
    return None


def _compatible_units(first: Optional[str], second: Optional[str]) -> bool:
    """True when both amounts use the same known currency.

    Different scales are safe for ratios and can be normalized for sums.
    """
    if not first or not second or "unknown" in first.lower() or "unknown" in second.lower():
        return False
    currency_a = _unit_currency(first)
    currency_b = _unit_currency(second)
    return currency_a is not None and currency_a == currency_b



def _make_metric(
    value: float,
    period: str,
    unit: str,
    page_number: int,
    raw_text: str,
    statement_basis: str = "unknown",
) -> FinancialMetric:
    citation_text = (raw_text or "").strip()[:700]

    return FinancialMetric(
        value=float(value),
        unit=unit,
        fiscal_period=period,
        page_number=page_number,
        raw_text=citation_text,
        statement_basis=statement_basis,
        citation={
            "page_number": page_number,
            "text": citation_text,
        },
    )


def _make_periods(years: List[int]) -> List[str]:
    return [f"FY{year}" for year in years]


def _extract_years(text: str) -> List[int]:
    """
    Extract fiscal-year labels in document order.

    Calendar-style labels (2025, 2024) and Indian financial-year labels
    (2025-26, 2024-25) are supported. A range is represented by its
    ending year (FY2026, FY2025).
    """
    years = []
    pattern = re.compile(
        r"\b(?:FY\s*|FISCAL\s+YEAR\s*)?(20\d{2})\s*[-/]\s*(\d{2}|20\d{2})\b"
        r"|\b(?:FY\s*|FISCAL\s+YEAR\s*)?(20\d{2})\b",
        re.I,
    )

    for match in pattern.finditer(text or ""):
        if match.group(1):
            start_year = int(match.group(1))
            end_token = match.group(2)
            end_year = int(end_token)
            if len(end_token) == 2:
                end_year = (start_year // 100) * 100 + end_year
                if end_year < start_year:
                    end_year += 100
            year = end_year
        else:
            year = int(match.group(3))

        if 1990 <= year <= 2100 and year not in years:
            years.append(year)

    return years


# ---------------------------------------------------------------------
# COMPANY NAME
# ---------------------------------------------------------------------


def _extract_company_name(pages) -> Optional[str]:
    """Identify the reporting entity while down-ranking publishers and award bodies.

    The function is deliberately company-agnostic: it uses issuer/legal-filing
    context rather than a list of company names. Names introduced by "published
    by", "prepared by", "recognised by", etc. are not treated as the issuer
    unless stronger issuer evidence independently supports that candidate.
    """
    candidates: Dict[str, int] = {}
    excluded_context = re.compile(
        r"\b(stock exchange|securities exchange|registrar|transfer agent|"
        r"statutory auditor|auditors|bankers|depository|listing|exchange)\b",
        re.I,
    )
    exchange_names = re.compile(
        r"\b(?:BSE|NATIONAL STOCK EXCHANGE|NEW YORK STOCK EXCHANGE|"
        r"NASDAQ|LONDON STOCK EXCHANGE)\b",
        re.I,
    )
    publisher_context = re.compile(
        r"\b(?:published|publication|publisher|prepared|produced|printed|"
        r"distributed|powered|sponsored|recognition|recognised|recognized|"
        r"award|awarded|ranking|ranked|survey|media partner|certified)\b",
        re.I,
    )
    publisher_prefix = re.compile(
        r"(?:^|\b)(?:published\s+by|prepared\s+by|produced\s+by|"
        r"printed\s+by|distributed\s+by|powered\s+by|sponsored\s+by|"
        r"recognised\s+by|recognized\s+by|awarded\s+by|by)\s*$",
        re.I,
    )
    issuer_context = re.compile(
        r"\b(?:issuer|reporting\s+entity|reporting\s+company|company\s+name|"
        r"annual\s+report\s+of|integrated\s+report\s+of|financial\s+statements\s+of|"
        r"corporate\s+identity|registered\s+office|company\s+registration|\bCIN\b)\b",
        re.I,
    )


    # Repeated annual-report headers are strong issuer evidence. Match the
    # title entity to a legal company name before scoring incidental mentions
    # such as customers, partners, award bodies, or case-study subjects.
    report_title_counts: Dict[str, int] = {}
    report_title_pattern = re.compile(
        r"\b([A-Z][A-Za-z0-9&.,'()\- ]{1,70}?)\s+"
        r"(?:Integrated\s+)?Annual\s+Report\b",
        re.I,
    )

    for page in pages[:30]:
        for line in _page_text(page).splitlines():
            line = _normalize_text(line).strip()
            if not line or len(line) > 300:
                continue

            for title_match in report_title_pattern.finditer(line):
                title_name = re.sub(
                    r"\s+", " ", title_match.group(1)
                ).strip(" ,.;:-")
                title_name = re.sub(
                    r"\s+Integrated$", "", title_name, flags=re.I
                ).strip()

                if title_name and len(title_name) <= 70:
                    key = title_name.casefold()
                    existing = next(
                        (name for name in report_title_counts
                         if name.casefold() == key),
                        title_name,
                    )
                    report_title_counts[existing] = (
                        report_title_counts.get(existing, 0) + 1
                    )

    legal_name_counts: Dict[str, int] = {}
    for page in pages[:30]:
        for line in _page_text(page).splitlines():
            line = _normalize_text(line)
            if not line or len(line) > 300:
                continue

            for legal_match in _LEGAL_NAME.finditer(line):
                legal_name = re.sub(
                    r"\s+", " ", legal_match.group(0)
                ).strip(" ,.;:-")
                key = legal_name.casefold()
                existing = next(
                    (name for name in legal_name_counts
                     if name.casefold() == key),
                    legal_name,
                )
                legal_name_counts[existing] = (
                    legal_name_counts.get(existing, 0) + 1
                )

    repeated_titles = [
        (name, count)
        for name, count in report_title_counts.items()
        if count >= 3
    ]

    title_matches = []
    for title_name, title_count in repeated_titles:
        for legal_name, legal_count in legal_name_counts.items():
            if legal_name.casefold().startswith(title_name.casefold()):
                title_matches.append(
                    (title_count, legal_count, legal_name)
                )

    if title_matches:
        title_matches.sort(
            key=lambda item: (item[0], item[1], -len(item[2])),
            reverse=True,
        )
        return title_matches[0][2]

    for page_index, page in enumerate(pages[:30]):
        lines = [_normalize_text(x) for x in _page_text(page).splitlines()]
        for line_index, line in enumerate(lines):
            if not line or len(line) > 300:
                continue

            for match in _LEGAL_NAME.finditer(line):
                raw_candidate = re.sub(r"\s+", " ", match.group(0)).strip(" ,.;:-")
                raw_has_publisher_prefix = bool(re.match(
                    r"^(?:published\s+by|prepared\s+by|produced\s+by|printed\s+by|"
                    r"distributed\s+by|powered\s+by|sponsored\s+by|by)\s+",
                    raw_candidate, re.I,
                ))
                candidate = raw_candidate
                # Score the sentence containing the candidate separately so a
                # publisher mention in the preceding sentence cannot suppress
                # a genuine issuer name later on the same extracted PDF line.
                left_boundaries = [line.rfind(mark, 0, match.start()) for mark in (".", "!", "?")]
                segment_start = max(left_boundaries) + 1
                right_boundaries = [pos for mark in (".", "!", "?") if (pos := line.find(mark, match.end())) >= 0]
                segment_end = min(right_boundaries) + 1 if right_boundaries else len(line)
                candidate_sentence = line[segment_start:segment_end].strip()
                # If the regex spans sentence-like text, retain only the final
                # sentence's legal entity rather than publisher prose before it.
                if re.search(r"[.!?]\s+", candidate):
                    final_sentence = re.split(r"(?<=[.!?])\s+", candidate)[-1].strip()
                    final_match = _LEGAL_NAME.search(final_sentence)
                    if final_match:
                        candidate = final_match.group(0).strip(" ,.;:-")

                candidate = re.sub(
                    r"^(?:for|company|issuer|on behalf of|published by|prepared by|"
                    r"produced by|printed by|distributed by|powered by|sponsored by|"
                    r"recognised by|recognized by|awarded by|annual report of|"
                    r"integrated annual report of|integrated report of|by)\s+",
                    "", candidate, flags=re.I,
                )
                candidate = re.sub(r"\s+", " ", candidate).strip(" ,.;:-")
                title_pattern = re.compile(
                    r"\b(?:chief\s+executive\s+officer|chief\s+financial\s+officer|"
                    r"chief\s+operating\s+officer|chief\s+technology\s+officer|"
                    r"managing\s+director|executive\s+director|vice\s+president|"
                    r"president|chairman|chairperson|CEO|CFO|COO|CTO)\b", re.I,
                )
                title_matches = list(title_pattern.finditer(candidate))
                if title_matches:
                    suffix = candidate[title_matches[-1].end():].strip(" ,.;:-")
                    if suffix and _LEGAL_NAME.search(suffix):
                        candidate = suffix
                if not candidate or len(candidate) > 100:
                    continue

                # Re-anchor to the cleaned legal name; this matters when a PDF
                # text line concatenates a publisher sentence and issuer name.
                candidate_pos = line.rfind(candidate)
                if candidate_pos >= 0:
                    match_start, match_end = candidate_pos, candidate_pos + len(candidate)
                else:
                    match_start, match_end = match.start(), match.end()
                left_boundaries = [line.rfind(mark, 0, match_start) for mark in (".", "!", "?")]
                segment_start = max(left_boundaries) + 1
                right_boundaries = [pos for mark in (".", "!", "?") if (pos := line.find(mark, match_end)) >= 0]
                segment_end = min(right_boundaries) + 1 if right_boundaries else len(line)
                candidate_sentence = line[segment_start:segment_end].strip()
                before = line[:match_start].strip()
                after = line[match_end:].strip()
                context_lines = lines[max(0, line_index - 2):line_index + 3]
                context_lines[line_index - max(0, line_index - 2)] = candidate_sentence
                context = " ".join(context_lines)
                score = 0

                # A legal name on the opening pages is weak evidence only;
                # it must be supported by filing/issuer context to win.
                if page_index < 5:
                    score += 2
                if re.search(r"\bfor\s+" + re.escape(candidate), line, re.I):
                    score += 18
                if re.search(
                    r"\b(?:issuer|company|reporting entity|reporting company)\s*:?\s*"
                    + re.escape(candidate), context, re.I,
                ):
                    score += 16
                if issuer_context.search(context):
                    score += 8
                if re.search(r"\b(?:annual report|form\s+10-k|integrated report)\b", context, re.I):
                    score += 5
                if re.search(r"\b(?:limited|incorporated|corporation|llc|llp|plc|gmbh|ag)\b", candidate, re.I):
                    score += 1

                # Explicit attribution to a publisher/award provider is strong
                # negative evidence, even if that organisation has a legal suffix.
                if raw_has_publisher_prefix or publisher_prefix.search(before):
                    score -= 35
                if publisher_context.search(context) and not issuer_context.search(context):
                    score -= 12
                strong_issuer_evidence = bool(
                    re.search(r"\bfor\s+" + re.escape(candidate), candidate_sentence, re.I)
                    or re.search(r"\b(?:issuer|company|reporting entity|reporting company)\s*:?\s*" + re.escape(candidate), context, re.I)
                    or re.search(r"\b(?:annual report|integrated report)\s+of\s+" + re.escape(candidate), candidate_sentence, re.I)
                )
                if excluded_context.search(context) and not strong_issuer_evidence:
                    score -= 12
                if (exchange_names.search(candidate) or exchange_names.search(context)) and not strong_issuer_evidence:
                    score -= 20
                if re.search(r"\b(?:auditors?|chartered accountants|registrar|transfer agent)\b", context, re.I):
                    score -= 10

                # Avoid names appearing only as a by-line or footer credit.
                if re.match(r"^(?:USA|UK|India|Global)$", candidate, re.I):
                    score -= 20
                if after and re.match(r"^(?:recognition|award|ranking|survey)\b", after, re.I):
                    score -= 10

                if score > 0:
                    normalized_key = candidate.casefold()
                    # Preserve the best display spelling while accumulating
                    # repeated issuer evidence across the opening pages.
                    existing_key = next(
                        (key for key in candidates if key.casefold() == normalized_key),
                        candidate,
                    )
                    candidates[existing_key] = candidates.get(existing_key, 0) + score

    if not candidates:
        return None
    return max(candidates.items(), key=lambda item: (item[1], -len(item[0])))[0]


# ---------------------------------------------------------------------
# CONSOLIDATED / STANDALONE SECTION TRACKING
# ---------------------------------------------------------------------

def _section_heading(text: str) -> Optional[str]:
    """Detect standalone/consolidated financial-statement headings."""
    opening = "\n".join((text or "").splitlines()[:24]).lower()
    statement = r"\b(balance sheet|statement of profit|statement of income|financial statements|results of operations)\b"
    if re.search(r"\bstandalone\b", opening) and re.search(statement, opening):
        return "standalone"
    if re.search(r"\bconsolidated\b", opening) and re.search(statement, opening):
        return "consolidated"
    return None


def _build_page_sections(pages) -> Dict[int, str]:
    """Carry the last explicit statement basis forward until another heading."""
    sections: Dict[int, str] = {}
    current = "unknown"
    for index, page in enumerate(pages, start=1):
        page_num = _page_number(page, index)
        heading = _section_heading(_page_text(page))
        if heading:
            current = heading
        sections[page_num] = current
    return sections


def _is_standalone_page(
    page_num: int,
    sections: Dict[int, str],
) -> bool:
    return sections.get(page_num) == "standalone"


# ---------------------------------------------------------------------
# STATEMENT ROW PARSING
# ---------------------------------------------------------------------

def _matches_label(line: str, field_name: str) -> bool:
    """
    Match metric labels at the beginning of a statement row.

    Narrative mentions in the middle of sentences are deliberately
    excluded.
    """
    patterns = _METRIC_LABELS.get(field_name, [])

    return any(
        re.search(pattern, line, re.I)
        for pattern in patterns
    )


def _is_narrative_line(line: str) -> bool:
    """
    Exclude narrative disclosures that mention financial metrics
    but are not actual statement rows.
    """
    text = (line or "").lower()

    narrative_signals = (
        "was $",
        "were $",
        "increased to",
        "decreased to",
        "increased by",
        "decreased by",
        "reduced by",
        "compared with",
        "compared to",
        "for 2024 and 2025",
        "changes in foreign exchange rates",
        "foreign exchange rates",
        "primarily due to",
        "as a result of",
        "million in 20",
        "billion in 20",
        "equal to the estimated",
        "estimated fair value",
        "obligations",
        "liabilities equal",
        "refer to note",
        "see note",
        "revenue and ebitda growth",
        "growth for the digital services business",
        "borrowings taken prior to",
        "borrowings availed prior to",
        "taken prior to 1st april",
        "taken prior to april",
        "prior to 1st april",
        "prior to april",
    )

    if any(signal in text for signal in narrative_signals):
        return True

    # Financial metrics must be table-like rows, not business commentary.
    if re.search(r"\\b(?:growth|grew|declined|increased|decreased)\\b", text) and re.search(
        r"\\b(?:business|segment|during|year-on-year|compared)\\b", text
    ):
        return True

    return False


def _clean_row_values(line: str) -> List[float]:
    """Extract numeric values without discarding valid small financial amounts."""
    values = _extract_numbers(line)
    if len(values) >= 3 and abs(values[0]) < 100 and max(map(abs, values[1:])) >= 1000:
        values = values[1:]
    return values


def _get_table_periods(
    page_text: str,
    values_count: int,
    row_index: Optional[int] = None,
) -> List[str]:
    """Find a nearby fiscal-year header without borrowing years from data rows.

    Headers may be separated from the first financial row by intervening
    statement rows, so the look-back is intentionally bounded. Candidate
    lines must contain year labels only (plus header words), not financial
    amounts or narrative numbers.
    """
    lines = (page_text or "").splitlines()
    if row_index is None:
        search_lines = lines[:35]
    else:
        search_lines = lines[max(0, row_index - 35):row_index + 1]

    candidates = []
    for line in reversed(search_lines):
        years = _extract_years(line)
        if len(years) < values_count:
            continue

        remainder = re.sub(r"\b20\d{2}\s*[-/]\s*\d{2,4}\b", "", line)
        remainder = _YEAR_TOKEN.sub("", remainder)
        remainder = re.sub(r"\b(?:FY|FISCAL\s+YEAR)\b", "", remainder, flags=re.I)
        if re.search(r"\d", remainder):
            continue
        if len(years) == values_count:
            return _make_periods(years[:values_count])
        if not candidates:
            candidates = years[:values_count]

    if len(candidates) < values_count:
        return []
    return _make_periods(candidates[:values_count])



def _is_segment_page(page_text: str) -> bool:
    """Detect segment schedules where generic row labels are not group totals."""
    head = "\n".join((page_text or "").splitlines()[:35]).lower()
    has_segment = bool(re.search(r"\bsegment\b", head))
    has_segment_schedule_cue = bool(re.search(
        r"\b(?:information|results|assets|revenue|operating income|depreciation|"
        r"profit|margin|reportable|geographical)\b",
        head,
    ))
    return has_segment and has_segment_schedule_cue


def _row_is_explicit_group_total(line: str) -> bool:
    return bool(re.match(
        r"^\s*(?:consolidated|group|total consolidated)\b", line or "", re.I
    ))


def _metric_row_priority(field_name: str, line: str) -> int:
    """Prefer aggregate statement rows over subtotals or segment-like variants."""
    text = re.sub(r"\s+", " ", (line or "").strip().lower())
    if field_name == "revenue":
        priorities = (
            (r"^total revenues?\b", 120),
            (r"^revenue from operations\b", 115),
            (r"^revenue from contracts with customers\b", 112),
            (r"^operating revenues?\b", 108),
            (r"^revenue\b", 100),
            (r"^total net sales\b", 96),
            (r"^net sales\b", 90),
            (r"^total sales\b", 85),
            (r"^sales\b", 75),
            (r"^turnover\b", 70),
        )
    elif field_name == "expenses":
        priorities = (
            # Prefer the complete expense total over the narrower operating
            # expense subtotal when both appear in the same statement.
            (r"^total expenses\b", 125),
            (r"^total expenditure\b", 120),
            (r"^total operating expenses\b", 110),
            (r"^operating expenses\b", 105),
            (r"^operating,? selling,? general and administrative expenses\b", 105),
            (r"^selling,? general and administrative expenses\b", 100),
        )
    elif field_name == "net_profit":
        priorities = (
            # Prefer explicit after-tax profit over "profit for the year",
            # which may include post-tax associate/JV contributions.
            (r"^profit after tax\b", 130),
            (r"^consolidated net income\b", 125),
            (r"^profit for the year\b", 115),
            (r"^profit for the period\b", 112),
            (r"^net income\b", 105),
            (r"^net profit\b", 100),
        )
    elif field_name == "shareholders_equity":
        priorities = (
            (r"^total shareholders['’]?s? equity\b", 125),
            (r"^total stockholders['’]?s? equity\b", 125),
            (r"^total equity\b", 115),
            (r"^equity attributable to owners\b", 100),
        )
    else:
        priorities = ()
    for pattern, score in priorities:
        if re.search(pattern, text, re.I):
            return score
    return 80


def _metric_candidate_score(
    field_name: str,
    line: str,
    page_text: str,
    statement_basis: str,
) -> int:
    """Score source quality using statement context, not issuer-specific names."""
    score = _metric_row_priority(field_name, line)

    # D&A is frequently repeated in notes and reconciliations. Accept it
    # only from a primary financial statement page, not an arbitrary note.
    if field_name == "depreciation_amortization":
        page_lower_for_da = "\n".join((page_text or "").splitlines()[:25]).lower()
        if not re.search(
            r"\b(?:cash flow statement|statement of cash flows|"
            r"statement of profit and loss|statement of income|"
            r"statements of operations)\b",
            page_lower_for_da,
        ):
            return -1000

    if (
        field_name == "revenue"
        and re.match(r"^\s*total(?:\s|$)", line or "", re.I)
        and re.search(r"\bdisaggregated revenue information\b", page_text or "", re.I)
    ):
        score = 118
    if statement_basis == "consolidated":
        score += 30
    elif statement_basis == "standalone":
        score += 10
    else:
        score -= 15

    page_lower = (page_text or "").lower()
    segment_page = _is_segment_page(page_text)
    explicit_group = _row_is_explicit_group_total(line)
    if segment_page and not explicit_group:
        return -1000
    if segment_page and explicit_group:
        score += 15

    if re.search(
        r"\b(?:consolidated|group)\s+(?:balance sheet|statement of|statements of|"
        r"results of operations|cash flows?)\b",
        page_lower,
    ):
        score += 25
    elif re.search(
        r"\b(?:balance sheet|statement of profit|statement of income|"
        r"statements of operations|cash flow statement|results of operations)\b",
        page_lower,
    ):
        score += 15

    if re.search(r"\b(?:disaggregated revenue|revenue by geography|revenue by segment)\b", page_lower):
        score += 5 if field_name == "revenue" else -5
    if re.search(r"\b(?:note \d+|notes to the financial statements)\b", page_lower):
        score -= 3
    return score


def _extract_statement_metrics(
    pages,
    sections: Dict[int, str],
) -> Dict[str, List[FinancialMetric]]:
    collected = {name: [] for name in _METRIC_LABELS}
    best_scores: Dict[Tuple[str, str, str], int] = {}
    document_currency = _infer_document_currency(pages)
    inherited_statement_units: Dict[str, str] = {}

    for index, page in enumerate(pages, start=1):
        page_num = _page_number(page, index)
        text = _page_text(page)
        statement_basis = sections.get(page_num, "unknown")
        lines = [_normalize_text(line) for line in text.splitlines()]
        heading_unit = _statement_heading_unit(text)
        if (
            heading_unit != "Unknown"
            and re.search(r"\b(?:trillions?|billions?|millions?|crores?|lakhs?|thousands?)\b", heading_unit, re.I)
            and statement_basis in {"consolidated", "standalone"}
        ):
            inherited_statement_units[statement_basis] = heading_unit

        for line_index, line in enumerate(lines):
            if not line or _is_narrative_line(line):
                continue

            for field_name in _METRIC_LABELS:
                disaggregated_revenue_total = (
                    field_name == "revenue"
                    and re.match(r"^\s*total(?:\s|$)", line, re.I)
                    and re.search(r"\bdisaggregated revenue information\b", text, re.I)
                )
                if not _matches_label(line, field_name) and not disaggregated_revenue_total:
                    continue

                values = _clean_row_values(line)
                if not values or len(values) > 5:
                    continue
                periods = _get_table_periods(text, len(values), row_index=line_index)
                if len(periods) != len(values):
                    continue

                context_start = max(0, line_index - 10)
                unit_context = " ".join(lines[context_start:line_index + 1])
                unit = _detect_unit(unit_context)
                if unit == "Unknown":
                    leading_context = " ".join(lines[:min(12, len(lines))])
                    leading_unit = _detect_unit(leading_context)
                    if leading_unit != "Unknown":
                        unit = leading_unit
                if unit == "Unknown":
                    # Prefer an explicit unit declaration in the statement
                    # heading; do not infer from unrelated note disclosures.
                    unit = heading_unit
                if unit == "Unknown":
                    unit = inherited_statement_units.get(statement_basis, "Unknown")
                if unit == "Unknown":
                    # Use page-level units only when the page itself gives
                    # one unambiguous currency and scale.
                    page_unit = _detect_unit(text)
                    if page_unit != "Unknown":
                        unit = page_unit
                if unit == "Unknown" and document_currency:
                    local_scale_text = " ".join(lines[max(0, line_index - 10):line_index + 1]).lower()
                    if re.search(r"\btrillions?\b", local_scale_text):
                        unit = f"{document_currency} trillions"
                    elif re.search(r"\bbillions?\b", local_scale_text):
                        unit = f"{document_currency} billions"
                    elif re.search(r"\bmillions?\b", local_scale_text):
                        unit = f"{document_currency} millions"
                    elif re.search(r"\bthousands?\b", local_scale_text):
                        unit = f"{document_currency} thousands"
                    else:
                        unit = document_currency

                score = _metric_candidate_score(field_name, line, text, statement_basis)
                if score <= -100:
                    continue

                for value, period in zip(values, periods):
                    metric = _make_metric(
                        value=value, period=period, unit=unit,
                        page_number=page_num, raw_text=line,
                        statement_basis=statement_basis,
                    )
                    key = (field_name, period, statement_basis)
                    if score > best_scores.get(key, -10_000):
                        existing = collected[field_name]
                        existing[:] = [
                            item for item in existing
                            if not (
                                item.fiscal_period == period
                                and getattr(item, "statement_basis", "unknown") == statement_basis
                            )
                        ]
                        existing.append(metric)
                        best_scores[key] = score

    for metric_list in collected.values():
        metric_list.sort(
            key=lambda metric: (
                0 if getattr(metric, "statement_basis", "unknown") == "consolidated"
                else 1 if getattr(metric, "statement_basis", "unknown") == "standalone"
                else 2
            )
        )
    return collected


# ---------------------------------------------------------------------
# NARRATIVE DEPRECIATION EXTRACTION
# ---------------------------------------------------------------------

def _extract_narrative_depreciation(
    pages,
    sections: Optional[Dict[int, str]] = None,
) -> List[FinancialMetric]:
    """
    Extract D&A when a company reports it in a narrative expense disclosure.

    A nearby asset-register / PPE schedule is not an expense disclosure:
    references to cost, accumulated depreciation, or net book value make the
    snippet ambiguous and are rejected.
    """
    results = []
    schedule_terms = re.compile(
        r"\b(?:accumulated\s+depreciation|net\s+book\s+value|"
        r"gross\s+block|opening\s+gross\s+block|closing\s+gross\s+block|"
        r"cost\s+of\s+(?:property|plant|equipment)|"
        r"property[, ]+plant\s+and\s+equipment|"
        r"carrying\s+amount|useful\s+life)\b",
        re.I,
    )

    for index, page in enumerate(pages, start=1):
        page_num = _page_number(page, index)
        text = _normalize_text(_page_text(page))

        for match in re.finditer(
            r"depreciation\s+(?:and|&)\s+amortization",
            text,
            re.I,
        ):
            snippet = text[match.start():match.start() + 420]

            # Do not treat a fixed-asset roll-forward as a D&A expense.
            if schedule_terms.search(snippet):
                continue

            years = _extract_years(snippet)
            if len(years) < 2:
                continue

            values = []
            for number_match in _NUMBER_TOKEN.finditer(snippet):
                raw = number_match.group(0).strip()
                if re.fullmatch(r"20\d{2}", raw):
                    continue
                value = _parse_number(raw)
                if value is not None:
                    values.append(value)

            if len(values) < 2:
                continue

            count = min(len(values), len(years), 3)
            unit = _detect_unit(
                text[max(0, match.start() - 350):match.start() + 420]
            )
            if unit == "Unknown":
                continue

            for value, year in zip(values[:count], years[:count]):
                results.append(
                    _make_metric(
                        value=value,
                        period=f"FY{year}",
                        unit=unit,
                        page_number=page_num,
                        raw_text=snippet[:700],
                        statement_basis=(sections or {}).get(
                            page_num, "unknown"
                        ),
                    )
                )

            if results:
                return results

    return results


# ---------------------------------------------------------------------
# EBITDA
# ---------------------------------------------------------------------

def _find_by_period(
    metrics: List[FinancialMetric],
    period: str,
    statement_basis: Optional[str] = None,
) -> Optional[FinancialMetric]:
    matches = [m for m in metrics if m.fiscal_period == period]
    if statement_basis is not None:
        matches = [m for m in matches if getattr(m, "statement_basis", "unknown") == statement_basis]
    if not matches:
        return None
    return next(
        (m for m in matches if getattr(m, "statement_basis", "unknown") == "consolidated"),
        matches[0],
    )


def _convert_to_common_scale(
    value: float,
    unit: str,
) -> Tuple[float, str]:
    """Convert a financial amount to millions of its original currency."""
    text = (unit or "").lower()
    currency = _unit_currency(unit) or "Unknown"
    factors = (
        ("trillion", 1_000_000.0),
        ("billion", 1_000.0),
        ("crore", 10.0),
        ("million", 1.0),
        ("lakh", 0.1),
        ("thousand", 0.001),
    )
    for token, factor in factors:
        if token in text:
            return value * factor, f"{currency} millions"
    return value / 1_000_000.0, f"{currency} millions"


def _extract_ebitda(
    operating_income: List[FinancialMetric],
    depreciation: List[FinancialMetric],
) -> List[FinancialMetric]:
    """Calculate an explicitly labelled EBITDA proxy with two-source provenance."""
    results = []
    for op in operating_income:
        if op.value is None or not op.fiscal_period or not op.unit:
            continue
        basis = getattr(op, "statement_basis", "unknown")
        da = _find_by_period(depreciation, op.fiscal_period, basis)
        if da is None or da.value is None or not da.unit:
            continue
        if not _compatible_units(op.unit, da.unit):
            continue

        op_value, common_unit = _convert_to_common_scale(op.value, op.unit)
        da_value, da_unit = _convert_to_common_scale(da.value, da.unit)
        if common_unit != da_unit:
            continue

        total = op_value + da_value
        citations = {
            "page_number": op.page_number,
            "text": (
                f"EBITDA PROXY (not reported EBITDA): operating income "
                f"{op.value} {op.unit} (page {op.page_number}) converted to "
                f"{op_value:.6g} {common_unit}; plus depreciation and "
                f"amortization {da.value} {da.unit} (page {da.page_number}) "
                f"converted to {da_value:.6g} {common_unit}."
            ),
            "components": [
                {"metric": "operating_income", "page_number": op.page_number,
                 "raw_text": op.raw_text, "value": op.value, "unit": op.unit},
                {"metric": "depreciation_amortization", "page_number": da.page_number,
                 "raw_text": da.raw_text, "value": da.value, "unit": da.unit},
            ],
        }
        results.append(
            FinancialMetric(
                value=round(total, 3),
                fiscal_period=op.fiscal_period,
                unit=common_unit,
                page_number=op.page_number,
                raw_text=citations["text"],
                citation=citations,
                statement_basis=basis,
            )
        )
    return results



# ---------------------------------------------------------------------
# RATIO COMPUTATION
# ---------------------------------------------------------------------

def _ratio_metrics_compatible(first: FinancialMetric, second: FinancialMetric) -> bool:
    """Check ratio compatibility, including traceable same-page unknown units."""
    if _compatible_units(first.unit, second.unit):
        return True

    first_unit = (first.unit or "").strip().lower()
    second_unit = (second.unit or "").strip().lower()

    if first_unit != "unknown" or second_unit != "unknown":
        return False

    first_page = getattr(first, "page_number", None)
    second_page = getattr(second, "page_number", None)
    first_citation = getattr(first, "citation", None) or {}
    second_citation = getattr(second, "citation", None) or {}

    return bool(
        first_page is not None
        and first_page == second_page
        and isinstance(first_citation, dict)
        and isinstance(second_citation, dict)
        and first_citation.get("page_number") == first_page
        and second_citation.get("page_number") == second_page
        and first_citation.get("text")
        and second_citation.get("text")
    )


def _compute_ratios(
    revenue: List[FinancialMetric],
    net_profit: List[FinancialMetric],
    current_assets: List[FinancialMetric],
    current_liabilities: List[FinancialMetric],
    total_debt: List[FinancialMetric],
    shareholders_equity: List[FinancialMetric],
) -> FinancialRatios:
    """Compute ratios only from same-period, same-currency source metrics."""
    ratios = FinancialRatios()

    for rev in revenue:
        basis = getattr(rev, "statement_basis", "unknown")
        profit = _find_by_period(net_profit, rev.fiscal_period, basis)
        if (profit and rev.value is not None and profit.value is not None
                and rev.value != 0 and _ratio_metrics_compatible(rev, profit)):
            rev_value, _ = _convert_to_common_scale(rev.value, rev.unit or "")
            profit_value, _ = _convert_to_common_scale(profit.value, profit.unit or "")
            if rev_value:
                ratios.profit_margin = round(profit_value / rev_value, 4)
                break

    for assets in current_assets:
        basis = getattr(assets, "statement_basis", "unknown")
        current_liab = _find_by_period(current_liabilities, assets.fiscal_period, basis)
        if (current_liab and assets.value is not None and current_liab.value is not None
                and _ratio_metrics_compatible(assets, current_liab)):
            assets_value, _ = _convert_to_common_scale(assets.value, assets.unit or "")
            liab_value, _ = _convert_to_common_scale(current_liab.value, current_liab.unit or "")
            if liab_value:
                ratios.current_ratio = round(assets_value / liab_value, 4)
                break

    for debt in total_debt:
        basis = getattr(debt, "statement_basis", "unknown")
        equity = _find_by_period(shareholders_equity, debt.fiscal_period, basis)
        if (equity and debt.value is not None and equity.value is not None
                and _ratio_metrics_compatible(debt, equity)):
            debt_value, _ = _convert_to_common_scale(debt.value, debt.unit or "")
            equity_value, _ = _convert_to_common_scale(equity.value, equity.unit or "")
            if equity_value:
                ratios.debt_to_equity = round(debt_value / equity_value, 4)
                break

    return ratios


# ---------------------------------------------------------------------
# REVENUE TREND
# ---------------------------------------------------------------------


def _analyse_revenue_trend(
    revenue_metrics: List[FinancialMetric],
) -> Optional[RevenueTrend]:
    """Calculate a trend only across comparable periods and statement bases."""
    valid = [
        metric
        for metric in revenue_metrics
        if metric.value is not None and metric.fiscal_period
    ]

    if len(valid) < 2:
        return None

    consolidated = [
        m for m in valid
        if getattr(m, "statement_basis", "unknown") == "consolidated"
    ]

    if len(consolidated) >= 2:
        valid = consolidated
    else:
        basis = getattr(valid[0], "statement_basis", "unknown")
        valid = [
            m for m in valid
            if getattr(m, "statement_basis", "unknown") == basis
        ]

    if len(valid) < 2:
        return None

    # Never combine known currencies with unknown currencies, or
    # combine two different known currencies.
    currencies = {_unit_currency(m.unit) for m in valid}

    if len(currencies) != 1:
        return None

    # Unknown currency is acceptable only when the reported units
    # are consistent. This supports tables such as "in millions".
    if None in currencies:
        normalized_units = {
            re.sub(r"\s+", " ", (m.unit or "Unknown").strip().lower())
            for m in valid
        }
        if len(normalized_units) != 1:
            return None

        values = [float(m.value) for m in valid]
    else:
        values = [
            _convert_to_common_scale(
                float(m.value),
                m.unit or "",
            )[0]
            for m in valid
        ]

    def period_year(metric):
        match = re.search(r"\d{4}", metric.fiscal_period or "")
        return int(match.group(0)) if match else 0

    valid_and_values = sorted(
        zip(valid, values),
        key=lambda pair: period_year(pair[0]),
    )

    valid = [pair[0] for pair in valid_and_values]
    values = [pair[1] for pair in valid_and_values]

    if len({m.fiscal_period for m in valid}) != len(valid):
        return None

    periods = [m.fiscal_period for m in valid]
    first = values[0]
    last = values[-1]

    if first == 0:
        percentage_change = None
        direction = "unknown"
    else:
        percentage_change = round(
            ((last - first) / abs(first)) * 100,
            2,
        )

        if percentage_change > 1:
            direction = "increasing"
        elif percentage_change < -1:
            direction = "decreasing"
        else:
            direction = "stable"

    return RevenueTrend(
        periods=periods,
        values=values,
        direction=direction,
        percentage_change=percentage_change,
    )


# ---------------------------------------------------------------------
# RESULT COMPATIBILITY
# ---------------------------------------------------------------------

def _build_result_kwargs(data: dict) -> dict:
    """
    Keep compatibility with the project's ExtractionResult model.
    Only pass fields supported by the installed model version.
    """
    try:
        supported = {
            item.name
            for item in fields(ExtractionResult)
        }

        return {
            key: value
            for key, value in data.items()
            if key in supported
        }

    except TypeError:
        return data


# ---------------------------------------------------------------------
# MAIN ENTRY POINT
# ---------------------------------------------------------------------

_BALANCE_ROW_PATTERNS = {
    "total_assets": re.compile(r"^\s*total\s+assets\s*$", re.I),
    "current_assets": re.compile(r"^\s*total\s+current\s+assets\s*$", re.I),
    "current_liabilities": re.compile(r"^\s*total\s+current\s+liabilities\s*$", re.I),
    "shareholders_equity": re.compile(
        r"^\s*total\s+(?:shareholders|stockholders)['’]?s?\s+equity\s*$|"
        r"^\s*total\s+equity\s*$", re.I
    ),
    "total_equity_and_liabilities": re.compile(
        r"^\s*total\s+equity\s+and\s+liabilities\s*$|"
        r"^\s*total\s+liabilities,\s*redeemable.*shareholders", re.I
    ),
    "redeemable_nci": re.compile(r"^\s*redeemable\s+noncontrolling\s+interest\s*$", re.I),
}


def _extract_multiline_balance_sheet_metrics(pages, sections):
    """Read balance-sheet rows whose amounts are emitted on following lines.

    Many PDF text layers put a row label and each amount on separate lines.
    This parser is deliberately limited to pages explicitly identified as
    consolidated/standalone balance sheets and only accepts clear total rows.
    """
    output = {name: [] for name in (
        "total_assets", "current_assets", "current_liabilities",
        "shareholders_equity", "total_equity_and_liabilities", "redeemable_nci"
    )}
    inherited_unit = "Unknown"

    for index, page in enumerate(pages, start=1):
        page_num = _page_number(page, index)
        raw_text = _page_text(page)
        normalized = _normalize_text(raw_text)
        lower = normalized.lower()

        basis = sections.get(page_num, "unknown")
        if re.search(r"\bstandalone\s+balance\s+sheets?\b", lower):
            basis = "standalone"
        elif re.search(r"\bconsolidated\s+balance\s+sheets?\b", lower):
            basis = "consolidated"

        if basis not in {"consolidated", "standalone"}:
            continue

        # Balance sheets often continue onto a second PDF page. The heading
        # may be absent there, while the page is still explicitly classified
        # by _build_page_sections and contains the equity/liabilities block.
        has_balance_sheet_heading = bool(re.search(r"balance sheets?\b", lower))
        has_balance_sheet_continuation = bool(re.search(
            r"\b(?:equity\s+and\s+liabilities|total\s+equity|"
            r"total\s+liabilities)\b", lower
        ))
        if not has_balance_sheet_heading and not has_balance_sheet_continuation:
            continue

        lines = [_normalize_text(line) for line in raw_text.splitlines()]
        years = _extract_years(" ".join(lines[:45]))
        if len(years) < 2:
            continue
        periods = _make_periods(years[:3])

        unit = _detect_unit(" ".join(lines[:45]))
        if unit == "Unknown":
            unit = _detect_unit(raw_text)
        if unit == "Unknown":
            # A named "crore" or "million" scale is meaningful even if the
            # currency symbol is emitted elsewhere in the statement.
            if re.search(r"\bcrores?\b", lower):
                unit = "INR crores"
            elif re.search(r"\bmillions?\b", lower):
                unit = "USD millions"
        if unit != "Unknown":
            inherited_unit = unit
        else:
            # Continuation pages commonly omit the unit heading; inherit it
            # only from the immediately preceding balance-sheet page.
            unit = inherited_unit

        for line_index, line in enumerate(lines):
            matched_field = next(
                (field for field, pattern in _BALANCE_ROW_PATTERNS.items()
                 if pattern.match(line)),
                None,
            )

            # Some PDF text layers keep the label and values on one line.
            # Prefer the exact "Total equity" row over the preceding
            # "Total equity attributable to owners" subtotal.
            inline_equity = re.match(
                r"^\s*total\s+equity\s+(?!attributable\b|and\s+liabilities\b)(.+)$",
                line,
                re.I,
            )
            if matched_field is None and inline_equity:
                inline_values = _extract_numbers(inline_equity.group(1))
                if 2 <= len(inline_values) <= 3:
                    for value, period in zip(inline_values[:len(periods)], periods):
                        output["shareholders_equity"].append(_make_metric(
                            value=value,
                            period=period,
                            unit=unit,
                            page_number=page_num,
                            raw_text=line[:700],
                            statement_basis=basis,
                        ))
                    continue

            if not matched_field:
                continue

            values = []
            # Collect amount tokens from the lines immediately following
            # the row label, stopping at the next recognizable row label.
            for candidate in lines[line_index + 1:line_index + 9]:
                if not candidate:
                    continue
                if any(pattern.match(candidate) for pattern in _BALANCE_ROW_PATTERNS.values()):
                    break
                if re.match(
                    r"^(?:assets|liabilities|equity|current assets|current liabilities|"
                    r"non-current assets|non-current liabilities|financial assets|"
                    r"financial liabilities|shareholders['’]? equity|"
                    r"equity and liabilities)\b",
                    candidate, re.I
                ):
                    break
                # Ignore note references and page/heading noise. Values in
                # these statement tables are usually isolated on their lines.
                nums = _extract_numbers(candidate)
                if nums:
                    values.extend(nums)
                if len(values) >= len(periods):
                    break

            if len(values) < 2 or len(values) > 3:
                continue

            for value, period in zip(values[:len(periods)], periods):
                output[matched_field].append(_make_metric(
                    value=value,
                    period=period,
                    unit=unit,
                    page_number=page_num,
                    raw_text=f"{line} — {' | '.join(lines[line_index + 1:line_index + 1 + 8])}".strip()[:700],
                    statement_basis=basis,
                ))

    return output


def _prefer_multiline_balance_metrics(extracted, multiline):
    """Prefer explicit consolidated balance-sheet totals over note fragments."""
    for field in ("total_assets", "current_assets", "current_liabilities", "shareholders_equity"):
        candidates = multiline.get(field, [])
        if not candidates:
            continue
        consolidated = [m for m in candidates if m.statement_basis == "consolidated"]
        if consolidated:
            candidates = consolidated
        existing = extracted.get(field, [])
        # Replace same-basis/period values from weaker matches with the
        # explicitly identified balance-sheet total row.
        for candidate in candidates:
            existing = [
                old for old in existing
                if not (
                    old.fiscal_period == candidate.fiscal_period
                    and old.statement_basis == candidate.statement_basis
                )
            ]
            existing.append(candidate)
        extracted[field] = existing

    # Total liabilities are not always printed as a standalone row. Derive
    # only from the accounting identity, subtracting redeemable NCI where it
    # is separately presented outside shareholders' equity (e.g. Walmart).
    assets = extracted.get("total_assets", [])
    equity = extracted.get("shareholders_equity", [])
    redeemable = multiline.get("redeemable_nci", [])
    for asset in assets:
        eq = _find_by_period(equity, asset.fiscal_period, asset.statement_basis)
        if eq is None or asset.value is None or eq.value is None:
            continue
        # Equity attributable to owners is not total group equity when a
        # consolidated report has non-controlling interests. Do not derive
        # liabilities from that subtotal unless a true total-equity row was
        # selected by the statement parser.
        if (
            asset.statement_basis == "consolidated"
            and re.search(r"equity attributable to owners", eq.raw_text or "", re.I)
        ):
            continue
        r_nci = _find_by_period(redeemable, asset.fiscal_period, asset.statement_basis)
        nci_value = r_nci.value if r_nci and r_nci.value is not None else 0.0
        if not _compatible_units(asset.unit, eq.unit):
            continue
        if r_nci and not _compatible_units(asset.unit, r_nci.unit):
            continue
        liabilities_value = asset.value - eq.value - nci_value
        if liabilities_value < 0:
            continue
        extracted.setdefault("liabilities", [])
        extracted["liabilities"] = [
            old for old in extracted["liabilities"]
            if not (old.fiscal_period == asset.fiscal_period
                    and old.statement_basis == asset.statement_basis)
        ]
        derived_text = (
            f"Derived total liabilities = total assets ({asset.value}) "
            f"- total shareholders' equity ({eq.value})"
            + (f" - redeemable noncontrolling interest ({nci_value})" if r_nci else "")
        )
        derived_metric = _make_metric(
            value=liabilities_value,
            period=asset.fiscal_period,
            unit=asset.unit,
            page_number=asset.page_number,
            raw_text=derived_text,
            statement_basis=asset.statement_basis,
        )
        # A derived balance-sheet figure depends on two source rows, which
        # can be on different PDF pages. Keep both provenance components.
        components = [
            {
                "metric": "total_assets",
                "page_number": asset.page_number,
                "value": asset.value,
                "text": asset.raw_text,
            },
            {
                "metric": "total_equity",
                "page_number": eq.page_number,
                "value": eq.value,
                "text": eq.raw_text,
            },
        ]
        if r_nci:
            components.append({
                "metric": "redeemable_noncontrolling_interest",
                "page_number": r_nci.page_number,
                "value": r_nci.value,
                "text": r_nci.raw_text,
            })
        derived_metric.citation = {
            "page_number": asset.page_number,
            "text": derived_text,
            "components": components,
        }
        extracted["liabilities"].append(derived_metric)
    return extracted


def extract_financials(
    file_path,
    document_id: str = "",
) -> ExtractionResult:
    """
    Extract financial metrics from a PDF, DOCX or TXT document.

    The Document Agent remains responsible for text extraction.
    This module performs financial statement parsing and calculations.
    """
    path = Path(file_path)

    logger.info(
        "Financial extraction starting: %s (document_id=%s)",
        path.name,
        document_id,
    )

    pages = extract_text(path)

    if not pages:
        raise ValueError(
            "No pages were returned by the document extractor."
        )

    first_pages_text = "\n".join(_page_text(page) for page in pages[:5]).lower()
    generated_report_markers = (
        "finsight ai financial analysis report",
        "generated by finsight",
        "finsight ai report",
    )
    has_finsight_brand = "finsight" in first_pages_text
    has_report_cues = ("financial analysis" in first_pages_text or "source page" in first_pages_text)
    if any(marker in first_pages_text for marker in generated_report_markers) or (has_finsight_brand and has_report_cues):
        raise ValueError(
            "This appears to be a FinSight-generated analysis report, not an original "
            "company financial filing. Upload the original annual report or 10-K."
        )

    company_name = _extract_company_name(pages)

    sections = _build_page_sections(pages)

    extracted = _extract_statement_metrics(
        pages,
        sections,
    )
    multiline_balance = _extract_multiline_balance_sheet_metrics(pages, sections)
    extracted = _prefer_multiline_balance_metrics(extracted, multiline_balance)

    # Prefer an explicit statement row. If none exists, accept a narrative
    # expense disclosure only when it is not an asset-register schedule.
    depreciation = extracted.get("depreciation_amortization", [])
    if not depreciation:
        depreciation = _extract_narrative_depreciation(pages, sections)

    operating_income = extracted.get(
        "operating_income",
        [],
    )

    ebitda = _extract_ebitda(
        operating_income,
        depreciation,
    )

    ratios = _compute_ratios(
        revenue=extracted.get("revenue", []),
        net_profit=extracted.get("net_profit", []),
        current_assets=extracted.get("current_assets", []),
        current_liabilities=extracted.get(
            "current_liabilities",
            [],
        ),
        total_debt=extracted.get("total_debt", []),
        shareholders_equity=extracted.get(
            "shareholders_equity",
            [],
        ),
    )

    revenue_trend = _analyse_revenue_trend(
        extracted.get("revenue", [])
    )

    errors = []

    missing_balance = [
        name
        for name in (
            "total_assets",
            "liabilities",
        )
        if not extracted.get(name)
    ]

    if missing_balance:
        errors.append(
            "Could not confidently extract these balance sheet "
            "metrics: " + ", ".join(missing_balance)
        )

    if not ebitda:
        errors.append(
            "EBITDA or its operating-income-plus-depreciation "
            "proxy could not be confidently calculated."
        )

    if not extracted.get("net_profit"):
        errors.append("Net Profit was not confidently extracted; profit margin cannot be calculated.")
    if ratios.profit_margin is None:
        errors.append("Profit Margin unavailable: same-period revenue and net profit in the same known currency are required.")
    if ratios.current_ratio is None:
        errors.append("Current Ratio unavailable: same-period current assets and current liabilities in the same known currency are required.")
    if ratios.debt_to_equity is None:
        errors.append("Debt-to-Equity unavailable: same-period total debt and shareholders' equity in the same known currency are required.")

    if not company_name:
        errors.append(
            "Company name could not be confidently identified."
        )

    result_data = {
        "document_id": document_id,
        "company_name": company_name,

        "revenue": extracted.get("revenue", []),
        "expenses": extracted.get("expenses", []),
        "net_profit": extracted.get("net_profit", []),

        "total_assets": extracted.get("total_assets", []),
        "current_assets": extracted.get("current_assets", []),
        "liabilities": extracted.get("liabilities", []),
        "current_liabilities": extracted.get(
            "current_liabilities",
            [],
        ),
        "shareholders_equity": extracted.get(
            "shareholders_equity",
            [],
        ),
        "total_debt": extracted.get("total_debt", []),

        "operating_income": operating_income,
        "depreciation_amortization": depreciation,
        "ebitda": ebitda,

        "ratios": ratios,
        "revenue_trend": revenue_trend,
        "extraction_errors": errors,
    }

    result = ExtractionResult(
        **_build_result_kwargs(result_data)
    )

    logger.info(
        "Financial extraction completed: company=%s, revenue=%d, "
        "net_profit=%d, EBITDA=%d",
        company_name or "unknown",
        len(result.revenue),
        len(result.net_profit),
        len(result.ebitda),
    )

    return result
