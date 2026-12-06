"""
Financial Extraction Agent.

Extracts financial metrics from parsed financial documents.
Prioritizes consolidated financial statements, preserves source citations,
and avoids treating narrative references or standalone statements as
consolidated financial results.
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
        \d{1,3}(?:,\s?\d{3})+(?:\.\d+)?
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
    r"(?:Limited|Ltd\.?|Inc\.?|Incorporated|Corporation|Corp\.?)\b",
    re.IGNORECASE,
)

_METRIC_LABELS = {
    "revenue": [
        r"^\s*revenue\s+from\s+operations\b",
        r"^\s*total\s+revenue\b",
        r"^\s*operating\s+revenue\b",
        r"^\s*total\s+net\s+sales\b",
        r"^\s*net\s+sales\b",
        r"^\s*total\s+sales\b",
        r"^\s*revenue\b",
        r"^\s*turnover\b",
        r"^\s*sales\b",
    ],
    "expenses": [
        r"^\s*total\s+expenses\b",
        r"^\s*total\s+operating\s+expenses\b",
        r"^\s*total\s+expenditure\b",
        r"^\s*operating\s+expenses\b",
    ],
    "net_profit": [
        r"^\s*profit\s+after\s+tax\b",
        r"^\s*net\s+income\b",
        r"^\s*net\s+profit\b",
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
        r"^\s*total\s+liabilities\b"
        r"(?!\s+and\s+(?:stockholders|shareholders)"
        r"(?:['’]s?)?\s+equity\b)",
        r"^\s*liabilities\b",
    ],
    "current_liabilities": [
        r"^\s*total\s+current\s+liabilities\b",
        r"^\s*current\s+liabilities\b",
    ],
    "shareholders_equity": [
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
        r"^\s*operating\s+income\b",
        r"^\s*income\s+from\s+operations\b",
    ],
    "depreciation_amortization": [
        r"^\s*depreciation\s+and\s+amortization\b",
        r"^\s*depreciation\s+&\s+amortization\b",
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
    sample = (text or "").lower()

    is_inr = bool(
        re.search(
            r"\binr\b|\brs\.?\b|₹|indian rupee",
            sample,
        )
    )

    is_usd = bool(
        re.search(
            r"\busd\b|\bus\$\b|\$",
            sample,
        )
    )

    if re.search(r"\bcrores?\b|\bcrore\b", sample):
        return "INR crores" if is_inr or not is_usd else "USD crores"

    if re.search(r"\blakhs?\b", sample):
        return "INR lakhs" if is_inr or not is_usd else "USD lakhs"

    if re.search(r"\bbillions?\b|\bbn\b", sample):
        return "USD billions" if is_usd or not is_inr else "INR billions"

    if re.search(r"\bmillions?\b|\bmm\b", sample):
        return "USD millions" if is_usd or not is_inr else "INR millions"

    if is_inr:
        return "INR"

    if is_usd:
        return "USD"

    return "Unknown"


def _unit_multiplier(unit: str) -> float:
    unit = (unit or "").lower()

    if "billion" in unit:
        return 1000.0

    if "lakh" in unit:
        return 0.01

    return 1.0


def _compatible_units(
    first: Optional[str],
    second: Optional[str],
) -> bool:
    if not first or not second:
        return False

    a = first.lower()
    b = second.lower()

    if a == "unknown" or b == "unknown":
        return False

    currency_a = (
        "INR" if "inr" in a
        else "USD" if "usd" in a
        else None
    )

    currency_b = (
        "INR" if "inr" in b
        else "USD" if "usd" in b
        else None
    )

    if currency_a != currency_b:
        return False

    scale_a = (
        "crores" if "crore" in a
        else "millions" if "million" in a
        else "billions" if "billion" in a
        else "base"
    )

    scale_b = (
        "crores" if "crore" in b
        else "millions" if "million" in b
        else "billions" if "billion" in b
        else "base"
    )

    return scale_a == scale_b


def _make_metric(
    value: float,
    period: str,
    unit: str,
    page_number: int,
    raw_text: str,
) -> FinancialMetric:
    citation_text = (raw_text or "").strip()[:700]

    return FinancialMetric(
        value=float(value),
        unit=unit,
        fiscal_period=period,
        page_number=page_number,
        raw_text=citation_text,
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
        r"\b(20\d{2})\s*[-/]\s*(\d{2}|20\d{2})\b"
        r"|\b(20\d{2})\b"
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
    """Return a legal entity name without nearby executive job titles."""
    title_pattern = re.compile(
        r"\b(?:chief\s+executive\s+officer|chief\s+financial\s+officer|"
        r"president|chairman|chairperson|chief\s+operating\s+officer|"
        r"managing\s+director|ceo|cfo|coo)\b",
        re.I,
    )

    candidates = []
    for page in pages[:8]:
        for raw_line in _page_text(page).splitlines():
            line = _normalize_text(raw_line)
            if not line or len(line) > 160:
                continue
            if re.search(r"\b(?:the company|company overview|company profile)\b", line, re.I):
                continue

            match = _LEGAL_NAME.search(line)
            if not match:
                continue

            candidate = match.group(0).strip(" ,.;:-")
            # The filing cover often places the CEO's name/title immediately
            # before the legal entity, e.g. "Doug McMillon ... CEO Walmart Inc".
            title_matches = list(title_pattern.finditer(candidate))
            if title_matches:
                candidate = candidate[title_matches[-1].end():].strip(" ,.;:-")
                legal = _LEGAL_NAME.search(candidate)
                if legal:
                    candidate = legal.group(0).strip(" ,.;:-")

            candidate = re.sub(r"\s+", " ", candidate).strip()
            if candidate and len(candidate) <= 90:
                candidates.append(candidate)

    if not candidates:
        return None

    # Prefer the shortest valid legal-name suffix; it avoids absorbing
    # officer names and titles that precede the registered entity.
    return min(candidates, key=len)


# ---------------------------------------------------------------------
# CONSOLIDATED / STANDALONE SECTION TRACKING
# ---------------------------------------------------------------------

def _section_heading(text: str) -> Optional[str]:
    """
    Detect section changes only from prominent headings near the start
    of a page.
    """
    opening = "\n".join(
        (text or "").splitlines()[:18]
    ).lower()

    standalone_patterns = (
        r"standalone financial statements",
        r"standalone balance sheet",
        r"standalone statement of profit",
        r"standalone statement of income",
    )

    consolidated_patterns = (
        r"consolidated financial statements",
        r"consolidated balance sheet",
        r"consolidated statement of profit",
        r"consolidated statement of income",
    )

    if any(
        re.search(pattern, opening)
        for pattern in standalone_patterns
    ):
        return "standalone"

    if any(
        re.search(pattern, opening)
        for pattern in consolidated_patterns
    ):
        return "consolidated"

    return None


def _build_page_sections(pages) -> Dict[int, str]:
    sections = {}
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
        "for the year",
        "during the year",
        "changes in foreign exchange rates",
        "foreign exchange rates",
        "primarily due to",
        "as a result of",
        "million in 20",
        "billion in 20",
    )

    return any(
        signal in text
        for signal in narrative_signals
    )


def _clean_row_values(line: str) -> List[float]:
    """
    Extract table amounts from a labeled row.

    Infosys rows may contain:
      consolidated FY2026, consolidated FY2025, growth,
      standalone FY2026, standalone FY2025, growth.

    The first two actual amounts are the consolidated figures.
    """
    values = _extract_numbers(line)

    while len(values) >= 3:
        first = values[0]
        remaining = values[1:]

        if (
            abs(first) < 100
            and max(abs(value) for value in remaining) > 1000
        ):
            values.pop(0)
        else:
            break

    return values


def _get_table_periods(
    page_text: str,
    values_count: int,
    row_index: Optional[int] = None,
) -> List[str]:
    """Use only a nearby table header; never borrow years from elsewhere on a page."""
    lines = (page_text or "").splitlines()
    if row_index is None:
        search_lines = lines[:12]
    else:
        # Fiscal year headings normally appear immediately above the rows.
        search_lines = lines[max(0, row_index - 12):row_index + 1]

    candidates = []
    for line in reversed(search_lines):
        years = _extract_years(line)
        if len(years) >= values_count:
            candidates = years[:values_count]
            break
        if len(years) > len(candidates):
            candidates = years

    if len(candidates) < values_count:
        return []
    return _make_periods(candidates[:values_count])


def _extract_statement_metrics(
    pages,
    sections: Dict[int, str],
) -> Dict[str, List[FinancialMetric]]:
    collected = {
        name: []
        for name in _METRIC_LABELS
    }

    for index, page in enumerate(pages, start=1):
        page_num = _page_number(page, index)

        if _is_standalone_page(page_num, sections):
            continue

        text = _page_text(page)

        lines = [
            _normalize_text(line)
            for line in text.splitlines()
        ]

        page_unit = _detect_unit(text[:1200])

        for line_index, line in enumerate(lines):
            if not line:
                continue

            for field_name in _METRIC_LABELS:
                if not _matches_label(line, field_name):
                    continue

                if _is_narrative_line(line):
                    continue

                values = _clean_row_values(line)

                if not values:
                    continue

                if field_name in {
                    "revenue",
                    "expenses",
                    "total_assets",
                    "liabilities",
                }:
                    values = [
                        value
                        for value in values
                        if abs(value) >= 100
                    ]

                if not values:
                    continue

                # Financial statement rows normally have two or
                # three comparable period values.
                if len(values) > 5:
                    values = values[:3]

                periods = _get_table_periods(
                    text,
                    len(values),
                    row_index=line_index,
                )

                if not periods:
                    continue

                unit = page_unit

                if unit == "Unknown":
                    if re.search(
                        r"\binr\b|₹|\brs\.?\b|in\s+`|in\s+₹",
                        text[:1800],
                        re.I,
                    ):
                        unit = "INR crores"

                for value, period in zip(values, periods):
                    metric = _make_metric(
                        value=value,
                        period=period,
                        unit=unit,
                        page_number=page_num,
                        raw_text=line,
                    )

                    existing = collected[field_name]

                    same_period = [
                        item
                        for item in existing
                        if item.fiscal_period == period
                    ]

                    if not same_period:
                        existing.append(metric)

                    elif sections.get(page_num) == "consolidated":
                        existing[:] = [
                            item
                            for item in existing
                            if item.fiscal_period != period
                        ]
                        existing.append(metric)

    return collected


# ---------------------------------------------------------------------
# NARRATIVE DEPRECIATION EXTRACTION
# ---------------------------------------------------------------------

def _extract_narrative_depreciation(
    pages,
) -> List[FinancialMetric]:
    """
    Extract a depreciation-and-amortization disclosure when it is presented
    in narrative form rather than as a statement table row.

    Values are accepted only when the disclosure itself provides matching
    fiscal years. This avoids assigning guessed years to an arbitrary
    sequence of numbers.
    """
    results = []

    for index, page in enumerate(pages, start=1):
        page_num = _page_number(page, index)
        text = _normalize_text(_page_text(page))

        for match in re.finditer(
            r"depreciation\s+(?:and|&)\s+amortization",
            text,
            re.I,
        ):
            snippet = text[match.start():match.start() + 420]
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
            unit = _detect_unit(text[max(0, match.start() - 120):match.start() + 420])

            if unit == "Unknown":
                unit = _detect_unit(text[:1800])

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
) -> Optional[FinancialMetric]:
    for metric in metrics:
        if metric.fiscal_period == period:
            return metric

    return None


def _convert_to_common_scale(
    value: float,
    unit: str,
) -> Tuple[float, str]:
    """
    Convert values to millions for calculation.
    """
    unit = (unit or "").lower()

    if "billion" in unit:
        return (
            value * 1000.0,
            unit.replace("billions", "millions").replace(
                "billion",
                "million",
            ),
        )

    if "crore" in unit:
        return value, unit

    if "million" in unit:
        return value, unit

    return value, unit


def _extract_ebitda(
    operating_income: List[FinancialMetric],
    depreciation: List[FinancialMetric],
) -> List[FinancialMetric]:
    results = []

    for op in operating_income:
        if op.value is None or not op.fiscal_period:
            continue

        da = _find_by_period(
            depreciation,
            op.fiscal_period,
        )

        if da is None or da.value is None:
            continue

        if not _compatible_units(op.unit, da.unit):
            same_currency = (
                op.unit
                and da.unit
                and ("USD" in op.unit) == ("USD" in da.unit)
                and ("INR" in op.unit) == ("INR" in da.unit)
            )

            if not same_currency:
                continue

        op_value, op_unit = _convert_to_common_scale(
            op.value,
            op.unit or "",
        )

        da_value, da_unit = _convert_to_common_scale(
            da.value,
            da.unit or "",
        )

        if op_unit != da_unit:
            continue

        total = op_value + da_value

        results.append(
            _make_metric(
                value=round(total, 3),
                period=op.fiscal_period,
                unit=op_unit,
                page_number=op.page_number,
                raw_text=(
                    f"EBITDA proxy = operating income {op.value} "
                    f"+ depreciation and amortization {da.value}; "
                    f"both normalized to {op_unit}"
                ),
            )
        )

    return results


# ---------------------------------------------------------------------
# RATIO COMPUTATION
# ---------------------------------------------------------------------

def _compute_ratios(
    revenue: List[FinancialMetric],
    net_profit: List[FinancialMetric],
    current_assets: List[FinancialMetric],
    current_liabilities: List[FinancialMetric],
    total_debt: List[FinancialMetric],
    shareholders_equity: List[FinancialMetric],
) -> FinancialRatios:
    ratios = FinancialRatios()

    for rev in revenue:
        profit = _find_by_period(
            net_profit,
            rev.fiscal_period,
        )

        if (
            profit
            and rev.value
            and profit.value is not None
            and rev.value != 0
            and _compatible_units(rev.unit, profit.unit)
        ):
            ratios.profit_margin = round(
                profit.value / rev.value,
                4,
            )
            break

    for assets in current_assets:
        current_liab = _find_by_period(
            current_liabilities,
            assets.fiscal_period,
        )

        if (
            current_liab
            and assets.value is not None
            and current_liab.value
            and _compatible_units(
                assets.unit,
                current_liab.unit,
            )
        ):
            ratios.current_ratio = round(
                assets.value / current_liab.value,
                4,
            )
            break

    for debt in total_debt:
        equity = _find_by_period(
            shareholders_equity,
            debt.fiscal_period,
        )

        if (
            equity
            and debt.value is not None
            and equity.value
            and _compatible_units(debt.unit, equity.unit)
        ):
            ratios.debt_to_equity = round(debt.value / equity.value, 4)
            break

    return ratios


# ---------------------------------------------------------------------
# REVENUE TREND
# ---------------------------------------------------------------------

def _analyse_revenue_trend(
    revenue_metrics: List[FinancialMetric],
) -> Optional[RevenueTrend]:
    valid = [
        metric
        for metric in revenue_metrics
        if metric.value is not None and metric.fiscal_period
    ]

    if len(valid) < 2:
        return None

    valid.sort(
        key=lambda metric: int(
            re.search(
                r"\d{4}",
                metric.fiscal_period,
            ).group(0)
        )
    )

    periods = [
        metric.fiscal_period
        for metric in valid
    ]

    values = [
        float(metric.value)
        for metric in valid
    ]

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

    company_name = _extract_company_name(pages)

    sections = _build_page_sections(pages)

    extracted = _extract_statement_metrics(
        pages,
        sections,
    )

    depreciation = _extract_narrative_depreciation(pages)

    if not depreciation:
        depreciation = extracted.get(
            "depreciation_amortization",
            [],
        )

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
