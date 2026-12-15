
"""
FinSight AI - Comprehensive Financial Report Agent

Builds a structured financial report from saved extraction and red-flag
results. Missing values are never fabricated.

PDF generation uses only the Python standard library.
"""

from __future__ import annotations

import textwrap
from datetime import datetime, timezone
from typing import Any


SEVERITIES = ("critical", "high", "medium", "low")

# Light mint + teal visual theme
GREEN_DARK = (0.12, 0.27, 0.29)
GREEN_FOREST = (0.18, 0.39, 0.40)
GREEN_EMERALD = (0.24, 0.55, 0.52)
GREEN_LEAF = (0.38, 0.66, 0.60)
GREEN_SAGE = (0.66, 0.78, 0.72)
GREEN_MINT = (0.89, 0.95, 0.93)
GREEN_PALE = (0.94, 0.97, 0.96)
GREEN_LIGHT = (0.975, 0.985, 0.98)

TEXT_DARK = (0.16, 0.21, 0.22)
TEXT_MUTED = (0.42, 0.49, 0.50)
GRID = (0.82, 0.88, 0.87)
WHITE = (1.0, 1.0, 1.0)

RISK_COLORS = {
    "critical": (0.72, 0.20, 0.19),
    "high": (0.83, 0.43, 0.16),
    "medium": (0.82, 0.66, 0.20),
    "low": GREEN_EMERALD,
}

CARD_COLORS = [
    GREEN_DARK,
    GREEN_FOREST,
    GREEN_EMERALD,
    GREEN_SAGE,
]

METRIC_GROUPS = {
    "revenue": "Revenue",
    "expenses": "Operating Expenses",
    "net_profit": "Net Profit",
    "total_assets": "Total Assets",
    "current_assets": "Current Assets",
    "total_liabilities": "Total Liabilities",
    "liabilities": "Total Liabilities",
    "current_liabilities": "Current Liabilities",
    "shareholders_equity": "Shareholders' Equity",
    "total_debt": "Total Debt",
    "operating_income": "Operating Income",
    "depreciation_amortization": "Depreciation & Amortization",
    "ebitda": "EBITDA / EBITDA Proxy",
}


# ================================================================
# DATA NORMALIZATION
# ================================================================

def _plain(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return _plain(value.model_dump())
    if hasattr(value, "dict") and callable(value.dict):
        return _plain(value.dict())
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None

    try:
        result = float(str(value).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None

    if result != result or result in (float("inf"), float("-inf")):
        return None

    return result


def _first_present(data: dict, *keys: str) -> Any:
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return None


def _get_extraction_result(extraction: dict) -> dict:
    for key in ("result", "raw_result", "data", "extraction_result"):
        candidate = extraction.get(key)

        if isinstance(candidate, dict):
            nested = candidate.get("result")
            return nested if isinstance(nested, dict) else candidate

    if any(
        key in extraction
        for key in ("revenue", "expenses", "net_profit", "company_name")
    ):
        return extraction

    return {}


def _normalize_metric_items(metric_name: str, raw_items: Any) -> list[dict]:
    if raw_items is None:
        return []

    if isinstance(raw_items, dict):
        raw_items = [raw_items]

    if not isinstance(raw_items, list):
        raw_items = [{"value": raw_items}]

    normalized = []

    for item in raw_items:
        if not isinstance(item, dict):
            item = {"value": item}

        value = _number(
            _first_present(item, "value", "amount", "numeric_value")
        )

        if value is None:
            continue

        citation = item.get("citation")
        if not isinstance(citation, dict):
            citation = {}

        page = _first_present(item, "page_number", "page")
        if page is None:
            page = citation.get("page_number")

        evidence = _first_present(
            item, "raw_text", "evidence", "source_text"
        )
        if evidence is None:
            evidence = citation.get("text")

        normalized.append({
            "metric": metric_name,
            "value": value,
            "unit": item.get("unit"),
            "fiscal_period": _first_present(
                item, "fiscal_period", "period", "year"
            ),
            "page_number": page,
            "evidence": evidence,
            "statement_basis": _first_present(
                item, "statement_basis", "basis", "financial_statement_basis"
            ) or citation.get("statement_basis"),
            "citation": citation,
        })

    return normalized


def _normalize_metrics(result: dict) -> list[dict]:
    metrics = []

    for key, label in METRIC_GROUPS.items():
        if (
            key == "liabilities"
            and result.get("total_liabilities") is not None
        ):
            continue

        metrics.extend(
            _normalize_metric_items(label, result.get(key))
        )

    ratios = result.get("ratios")

    if isinstance(ratios, dict):
        for key, label in (
            ("profit_margin", "Profit Margin"),
            ("current_ratio", "Current Ratio"),
            ("debt_to_equity", "Debt-to-Equity"),
        ):
            value = _number(ratios.get(key))

            if value is None:
                continue

            metrics.append({
                "metric": label,
                "value": value,
                "unit": "%" if key == "profit_margin" else "x",
                "fiscal_period": None,
                "page_number": None,
                "evidence": None,
                "citation": {},
            })

    return metrics


def _latest_metric(result: dict, key: str) -> dict | None:
    items = _normalize_metric_items(
        METRIC_GROUPS.get(key, key.replace("_", " ").title()),
        result.get(key),
    )

    if not items:
        return None

    # Prefer consolidated values when both statement bases are present.
    # This keeps report KPIs consistent with the usual group-level view and
    # avoids an arbitrary standalone/consolidated tie-break.
    consolidated = [
        item for item in items
        if str(item.get("statement_basis") or "").strip().lower() == "consolidated"
    ]
    if consolidated:
        items = consolidated
    return sorted(
        items,
        key=lambda item: str(item.get("fiscal_period") or "")
    )[-1]


def _format_number(value: Any) -> str:
    number = _number(value)

    if number is None:
        return "Not available"

    return f"{number:,.2f}".rstrip("0").rstrip(".")


def _percentage_display(value: Any) -> str:
    number = _number(value)

    if number is None:
        return "Not available"

    percentage = number * 100 if abs(number) <= 1 else number
    return f"{percentage:.2f}%"


# ================================================================
# REPORT CONSTRUCTION
# ================================================================

def _build_executive_summary(
    result: dict,
    findings: list[dict],
    metrics: list[dict],
) -> list[str]:

    summary = [
        f"{len(metrics)} non-null financial metric values "
        "were identified in the saved extraction."
    ]

    for key, label in (
        ("revenue", "Revenue"),
        ("net_profit", "Net profit"),
        ("expenses", "Operating expenses"),
    ):
        metric = _latest_metric(result, key)

        if metric:
            period = metric.get("fiscal_period") or "Latest available period"
            unit = metric.get("unit") or ""
            summary.append(
                f"{label} for {period}: "
                f"{_format_number(metric['value'])} {unit}."
            )
        elif key != "expenses":
            summary.append(
                f"{label} was not available in the saved extraction."
            )

    trend = result.get("revenue_trend")

    if isinstance(trend, dict) and trend.get("direction"):
        change = _number(trend.get("percentage_change"))

        sentence = (
            f"Revenue trend: {str(trend['direction']).capitalize()}."
        )

        if change is not None:
            sentence = (
                f"Revenue trend: {str(trend['direction']).capitalize()}, "
                f"with a total change of {change:.2f}%."
            )

        summary.append(sentence)

    counts = {
        level: sum(
            str(item.get("severity", "")).lower() == level
            for item in findings
        )
        for level in SEVERITIES
    }

    summary.append(
        f"Risk review identified {len(findings)} saved finding(s): "
        f"{counts['critical']} critical, {counts['high']} high."
    )

    return summary


def build_comprehensive_report(
    document: dict,
    extraction: dict,
    red_flag_analysis: dict | None,
    company_comparison: dict | None = None,
) -> dict:

    document = _plain(document or {})
    extraction = _plain(extraction or {})
    red_flag_analysis = _plain(red_flag_analysis or {})

    result = _get_extraction_result(extraction)

    raw_findings = red_flag_analysis.get("findings", [])
    findings = (
        [item for item in raw_findings if isinstance(item, dict)]
        if isinstance(raw_findings, list)
        else []
    )

    severity_counts = {level: 0 for level in SEVERITIES}

    for finding in findings:
        severity = str(finding.get("severity", "low")).strip().lower()
        if severity in severity_counts:
            severity_counts[severity] += 1

    metrics = _normalize_metrics(result)

    ratios = result.get("ratios")
    if not isinstance(ratios, dict):
        ratios = {}

    trend = result.get("revenue_trend")
    if not isinstance(trend, dict):
        trend = {}

    missing = []
    seen_labels = set()

    for key, label in METRIC_GROUPS.items():
        if (
            key == "liabilities"
            and result.get("total_liabilities") is not None
        ):
            continue

        if label in seen_labels:
            continue

        if not _normalize_metric_items(label, result.get(key)):
            missing.append(label)

        seen_labels.add(label)

    company_name = (
        result.get("company_name")
        or result.get("company")
        or document.get("company_name")
        or "Not identified"
    )

    return {
        "report_type": "comprehensive_financial_report",
        "generated_at": datetime.now(timezone.utc).isoformat(),

        "document": {
            "document_id": document.get("document_id") or document.get("id"),
            "filename": document.get("filename") or "Unknown document",
            "status": document.get("status"),
            "company_name": company_name,
        },

        "extraction": {
            "status": extraction.get("status"),
            "extracted_at": extraction.get("extracted_at"),
            "metrics_count": len(metrics),
            "metrics": metrics,
            "raw_result": result,
        },

        "financial_analysis": {
            "revenue": _normalize_metric_items(
                "Revenue", result.get("revenue")
            ),
            "expenses": _normalize_metric_items(
                "Operating Expenses", result.get("expenses")
            ),
            "net_profit": _normalize_metric_items(
                "Net Profit", result.get("net_profit")
            ),
            "ratios": {
                "profit_margin": _number(ratios.get("profit_margin")),
                "current_ratio": _number(ratios.get("current_ratio")),
                "debt_to_equity": _number(ratios.get("debt_to_equity")),
            },
            "revenue_trend": trend,
            "missing_metrics": missing,
        },

        "executive_summary": _build_executive_summary(
            result, findings, metrics
        ),

        "red_flag_analysis": {
            "status": red_flag_analysis.get("status", "not_available"),
            "summary": {
                "total_findings": len(findings),
                **severity_counts,
            },
            "findings": findings,
        },

        # Comparison is optional because the existing report endpoint is
        # document-scoped. Never fabricate peer/company comparison data.
        "company_comparison": (
            _plain(company_comparison)
            if isinstance(company_comparison, dict)
            else {"status": "not_available", "comparisons": []}
        ),

        "outlook": {
            "basis": "historical_only",
            "revenue_trend": _plain(trend),
            "forecast": None,
            "note": "No forward forecast is generated from historical extraction alone.",
        },

        "limitations": [
            "Only values present in the saved extraction are reported.",
            "Missing financial metrics are not estimated or replaced with zero.",
            "Financial ratios are displayed only when supplied by the extraction.",
            "Red-flag findings reflect the saved Red Flag Agent output.",
            "Page citations and evidence are included when supplied by the source agents.",
        ],
    }


# ================================================================
# PDF UTILITIES
# ================================================================

def _pdf_safe(value: Any) -> str:
    text = str(value if value is not None else "")
    text = text.replace("\u2019", "'")
    text = text.replace("\u2013", "-")
    text = text.replace("\u2014", "-")
    text = text.replace("\u2022", "-")
    text = text.replace("\u00a0", " ")
    return text.encode("latin-1", errors="replace").decode("latin-1")


def _pdf_escape(value: Any) -> str:
    text = _pdf_safe(value)
    return (
        text.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
    )


def _compact_number(value: Any) -> str:
    number = _number(value)

    if number is None:
        return "N/A"

    absolute = abs(number)

    if absolute >= 1_000_000_000:
        return f"{number / 1_000_000_000:.2f}B"
    if absolute >= 1_000_000:
        return f"{number / 1_000_000:.2f}M"
    if absolute >= 1_000:
        return f"{number / 1_000:.2f}K"

    return _format_number(number)


def _money_display(metric: dict) -> str:
    value = _format_number(metric.get("value"))
    unit = metric.get("unit")
    return f"{value} {unit}".strip() if unit else value


def _metric_value_for_kpi(metrics: list[dict], name: str) -> dict | None:
    matches = [
        item for item in metrics
        if item.get("metric") == name
    ]

    if not matches:
        return None

    return sorted(
        matches,
        key=lambda item: str(item.get("fiscal_period") or "")
    )[-1]


# ================================================================
# PDF LAYOUT ENGINE
# ================================================================

class _PDFLayout:

    PAGE_WIDTH = 595
    PAGE_HEIGHT = 842

    LEFT = 42
    RIGHT = 553
    CONTENT_WIDTH = RIGHT - LEFT

    TOP = 785
    BOTTOM = 55

    def __init__(self):
        self.pages = []
        self.commands = []
        self.y = self.TOP
        self.page_number = 0
        self.comparison_card_position = None
        self.new_page()


    def new_page(self):
        if self.commands:
            self._finish_page()

        self.page_number += 1
        self.commands = []
        self.y = self.TOP

        self.text(42, 819, "FINSIGHT AI", 11, True, GREEN_DARK)
        self.text(420, 819, "FINANCIAL ANALYSIS REPORT", 8, True, GREEN_DARK)

        self.line(
            42, 800, 553, 800,
            GREEN_MINT, 0.8
        )

    def _finish_page(self):
        self.line(
            42, 43, 553, 43,
            GREEN_MINT, 0.8
        )

        self.text(
            42, 23,
            "Generated by FinSight AI Report Agent",
            7, False, TEXT_MUTED
        )

        self.text(
            500, 23,
            f"Page {self.page_number}",
            7, True, GREEN_DARK
        )

        self.pages.append(self.commands)

    def rect(self, x, y, width, height, color):
        r, g, b = color
        self.commands.append(
            f"{r:.3f} {g:.3f} {b:.3f} rg "
            f"{x:.2f} {y:.2f} {width:.2f} {height:.2f} re f"
        )

    def round_rect(self, x, y, width, height, radius, color):
        r, g, b = color
        k = 0.55228475 * radius
        self.commands.append(
            f"{r:.3f} {g:.3f} {b:.3f} rg "
            f"{x + radius:.2f} {y:.2f} m "
            f"{x + width - radius:.2f} {y:.2f} l "
            f"{x + width - radius + k:.2f} {y:.2f} "
            f"{x + width:.2f} {y + radius - k:.2f} "
            f"{x + width:.2f} {y + radius:.2f} c "
            f"{x + width:.2f} {y + height - radius:.2f} l "
            f"{x + width:.2f} {y + height - radius + k:.2f} "
            f"{x + width - radius + k:.2f} {y + height:.2f} "
            f"{x + width - radius:.2f} {y + height:.2f} c "
            f"{x + radius:.2f} {y + height:.2f} l "
            f"{x + radius - k:.2f} {y + height:.2f} "
            f"{x:.2f} {y + height - radius + k:.2f} "
            f"{x:.2f} {y + height - radius:.2f} c "
            f"{x:.2f} {y + radius:.2f} l "
            f"{x:.2f} {y + radius - k:.2f} "
            f"{x + radius - k:.2f} {y:.2f} "
            f"{x + radius:.2f} {y:.2f} c h f"
        )

    def line(self, x1, y1, x2, y2, color=GRID, width=0.7):
        r, g, b = color
        self.commands.append(
            f"{r:.3f} {g:.3f} {b:.3f} RG "
            f"{width:.2f} w "
            f"{x1:.2f} {y1:.2f} m "
            f"{x2:.2f} {y2:.2f} l S"
        )

    def text(self, x, y, value, size=9, bold=False, color=TEXT_DARK):
        r, g, b = color
        font = "F2" if bold else "F1"

        self.commands.append(
            f"{r:.3f} {g:.3f} {b:.3f} rg "
            f"BT /{font} {size:.2f} Tf "
            f"{x:.2f} {y:.2f} Td "
            f"({_pdf_escape(value)}) Tj ET"
        )

    def ensure(self, height):
        if self.y - height < self.BOTTOM:
            self.new_page()

    def paragraph(
        self,
        value,
        size=9,
        color=TEXT_DARK,
        indent=0,
        max_chars=None,
    ):
        value = _pdf_safe(value)
        max_chars = max_chars or max(32, int(105 - size * 2))

        wrapped = textwrap.wrap(
            value,
            width=max_chars,
            break_long_words=True,
            break_on_hyphens=True,
        ) or [""]

        line_height = size + 4

        severity = next(
            (
                level for level in SEVERITIES
                if f"[{level.upper()}]" in value.upper()
            ),
            None,
        )

        is_finding_title = severity is not None and value[:1].isdigit()

        if is_finding_title:
            risk_color = RISK_COLORS[severity]

            for line in wrapped:
                self.ensure(line_height + 4)
                self.text(
                    self.LEFT + 8,
                    self.y,
                    line,
                    size,
                    True,
                    risk_color,
                )
                self.y -= line_height

            self.y -= 8
            return

        for line in wrapped:
            self.ensure(line_height + 3)
            self.text(
                48 + indent,
                self.y,
                line,
                size,
                False,
                color,
            )
            self.y -= line_height

        self.y -= 3


    def comparison_attachment_card(self):
        """Draw a visible Comparison Agent PDF attachment card."""
        self.ensure(78)

        x = self.LEFT
        width = self.CONTENT_WIDTH
        height = 54
        bottom = self.y - height

        # Light card background and teal accent.
        self.rect(x, bottom, width, height, (0.94, 0.965, 0.97))
        self.rect(x, bottom, 4, height, GREEN_EMERALD)

        # PDF file badge.
        self.rect(x + 14, bottom + 13, 31, 29, WHITE)
        self.text(x + 19, bottom + 24, "PDF", 8, True, GREEN_FOREST)

        # Attachment title and supporting description.
        self.text(
            x + 55, bottom + 34,
            "ATTACHED: COMPARISON AGENT PDF",
            9, True, GREEN_DARK,
        )
        self.text(
            x + 55, bottom + 18,
            "Metric-wise analysis, evidence and comparison results",
            7.5, False, TEXT_MUTED,
        )

        # Visible Open PDF button.
        button_x = x + width - 112
        button_y = bottom + 13
        self.round_rect(
            button_x, button_y, 100, 29, 14,
            (0.88, 0.96, 0.89),
        )
        self.text(
            button_x + 17, button_y + 10,
            "OPEN PDF",
            8, True, (0.16, 0.39, 0.25),
        )

        # Store the exact clickable button coordinates for the API layer.
        self.comparison_card_position = (
            self.page_number - 1,
            [
                button_x - 3,
                button_y - 3,
                button_x + 103,
                button_y + 32,
            ],
        )

        # Separate the attachment card clearly from the next section.
        self.y = bottom - 30

    def section(self, title):
        # Reserve enough room and keep a clear gap after preceding content.
        self.ensure(60)
        self.y -= 12

        self.rect(
            self.LEFT,
            self.y - 8,
            self.CONTENT_WIDTH,
            23,
            GREEN_PALE,
        )
        self.rect(
            self.LEFT,
            self.y - 8,
            4,
            23,
            GREEN_EMERALD,
        )

        self.text(
            self.LEFT + 12,
            self.y,
            title.upper(),
            10.5,
            True,
            GREEN_DARK,
        )

        self.y -= 37


    def table(self, headers, rows, widths):
        x0 = self.LEFT
        total_width = sum(widths)
        row_height = 24

        def draw_header():
            self.rect(
                x0,
                self.y - 7,
                total_width,
                21,
                GREEN_MINT,
            )

            x = x0 + 7
            for header, width in zip(headers, widths):
                self.text(
                    x,
                    self.y,
                    _pdf_safe(header),
                    8,
                    True,
                    GREEN_DARK,
                )
                x += width

            self.y -= row_height

        self.ensure(row_height + 10)
        draw_header()

        for row_index, row in enumerate(rows):
            if self.y - row_height < self.BOTTOM:
                self.new_page()
                draw_header()

            if row_index % 2 == 0:
                self.rect(
                    x0,
                    self.y - 6,
                    total_width,
                    row_height,
                    GREEN_LIGHT,
                )

            x = x0 + 7

            for value, width in zip(row, widths):
                value = _pdf_safe(value)
                max_chars = max(7, int((width - 12) / 4.1))

                if len(value) > max_chars:
                    value = value[:max_chars - 3] + "..."

                self.text(
                    x,
                    self.y + 1,
                    value,
                    7.4,
                    False,
                    TEXT_DARK,
                )
                x += width

            self.line(
                x0,
                self.y - 7,
                x0 + total_width,
                self.y - 7,
                GREEN_MINT,
                0.35,
            )
            self.y -= row_height

        self.y -= 12


    def kpi_cards(self, cards):
        if not cards:
            return

        gap = 10
        column_width = (
            self.CONTENT_WIDTH - gap * (len(cards) - 1)
        ) / len(cards)

        prepared = []

        def wrap_card_text(value, font_size):
            max_chars = max(
                6,
                int((column_width - 18) / (font_size * 0.52))
            )

            return textwrap.wrap(
                _pdf_safe(value),
                width=max_chars,
                break_long_words=True,
                break_on_hyphens=True,
            ) or [""]

        for label, value, note in cards:
            label_lines = wrap_card_text(str(label).upper(), 6.8)
            value_lines = wrap_card_text(str(value), 8.5)
            note_lines = (
                wrap_card_text(str(note), 6.5)
                if note else []
            )

            content_height = (
                10
                + len(label_lines) * 9
                + 5
                + len(value_lines) * 12
                + (3 + len(note_lines) * 9 if note_lines else 0)
                + 8
            )

            prepared.append(
                (label_lines, value_lines, note_lines, content_height)
            )

        row_height = max(item[3] for item in prepared)
        self.ensure(row_height + 12)

        x = self.LEFT

        for card_index, (label_lines, value_lines, note_lines, _) in enumerate(prepared):
            self.rect(
                x,
                self.y - row_height + 2,
                column_width,
                row_height,
                GREEN_LIGHT,
            )
            self.rect(
                x,
                self.y - row_height + 2,
                3,
                row_height,
                CARD_COLORS[card_index % len(CARD_COLORS)],
            )
            text_x = x + 7
            current_y = self.y - 12

            for line in label_lines:
                self.text(
                    text_x, current_y,
                    line, 6.8, True, GREEN_DARK
                )
                current_y -= 9

            current_y -= 5

            for line in value_lines:
                self.text(
                    text_x, current_y,
                    line, 8.5, True, TEXT_DARK
                )
                current_y -= 12

            if note_lines:
                current_y -= 3

                for line in note_lines:
                    self.text(
                        text_x, current_y,
                        line, 6.5, False, TEXT_MUTED
                    )
                    current_y -= 9

            x += column_width + gap

        self.y -= row_height + 15

    def line_chart(self, labels, values, title="Revenue trend"):
        pairs = [
            (str(label), _number(value))
            for label, value in zip(labels, values)
        ]

        pairs = [
            (label, value)
            for label, value in pairs
            if value is not None
        ]

        if len(pairs) < 2:
            self.paragraph(
                "A trend chart requires at least two valid period values. "
                "No trend has been inferred.",
                8,
                TEXT_MUTED,
            )
            return

        self.ensure(195)

        self.text(48, self.y, title, 9, True, GREEN_DARK)
        self.y -= 15

        x_left = 90
        x_right = 535
        y_bottom = self.y - 105
        y_top = self.y - 15

        low = min(value for _, value in pairs)
        high = max(value for _, value in pairs)

        span = high - low
        if span == 0:
            span = max(abs(high) * 0.1, 1.0)

        low -= span * 0.12
        high += span * 0.12

        for index in range(4):
            fraction = index / 3
            y = y_bottom + fraction * (y_top - y_bottom)
            value = low + fraction * (high - low)

            self.line(x_left, y, x_right, y, GREEN_MINT, 0.6)
            self.text(
                43,
                y - 2,
                _compact_number(value),
                6.3,
                False,
                TEXT_MUTED,
            )

        points = []
        denominator = max(len(pairs) - 1, 1)

        for index, (_, value) in enumerate(pairs):
            x = (
                x_left
                + index * (x_right - x_left) / denominator
            )
            y = (
                y_bottom
                + (value - low) / (high - low)
                * (y_top - y_bottom)
            )
            points.append((x, y))

        for first, second in zip(points, points[1:]):
            self.line(
                first[0],
                first[1],
                second[0],
                second[1],
                GREEN_EMERALD,
                2.5,
            )

        for (x, y), (label, _) in zip(points, pairs):
            # Square markers with a white center
            self.rect(x - 3, y - 3, 6, 6, GREEN_FOREST)
            self.rect(x - 1.2, y - 1.2, 2.4, 2.4, WHITE)

            label = label if len(label) <= 11 else label[:10] + "."
            self.text(
                max(45, min(x - 18, 510)),
                y_bottom - 13,
                label,
                6.3,
                False,
                TEXT_MUTED,
            )

        self.y = y_bottom - 34

    def comparison_chart(self, entries, title="Balance sheet comparison"):
        valid = [
            (str(label), _number(value))
            for label, value in entries
        ]

        valid = [
            (label, value)
            for label, value in valid
            if value is not None and value >= 0
        ]

        if not valid:
            self.paragraph(
                "No comparable non-negative values were available for this chart.",
                8,
                TEXT_MUTED,
            )
            return

        self.ensure(35 + len(valid) * 25)
        self.text(48, self.y, title, 9, True, GREEN_DARK)
        self.y -= 18

        max_value = max(value for _, value in valid) or 1.0
        bar_x = 190
        max_width = 315

        for index, (label, value) in enumerate(valid):
            self.text(
                48,
                self.y + 3,
                label[:27],
                7.2,
                False,
                TEXT_DARK,
            )

            width = max(2, max_width * value / max_value)

            self.rect(
                bar_x,
                self.y - 2,
                max_width,
                10,
                GREEN_PALE,
            )

            bar_color = (
                GREEN_FOREST if index % 2 == 0
                else GREEN_EMERALD
            )

            self.rect(
                bar_x,
                self.y - 2,
                width,
                10,
                bar_color,
            )

            self.text(
                min(bar_x + width + 5, 500),
                self.y,
                _compact_number(value),
                6.8,
                False,
                TEXT_MUTED,
            )

            self.y -= 25

        self.y -= 8

    def risk_bars(self, summary):
        counts = [
            (
                level,
                int(_number(summary.get(level)) or 0)
            )
            for level in SEVERITIES
        ]

        total = sum(count for _, count in counts)

        self.ensure(135)
        self.text(48, self.y, "Findings by severity", 9, True, GREEN_DARK)
        self.y -= 20

        max_count = max(
            (count for _, count in counts),
            default=0,
        ) or 1

        for level, count in counts:
            self.text(
                48,
                self.y + 2,
                level.capitalize(),
                7.5,
                True,
                TEXT_DARK,
            )

            self.rect(
                125,
                self.y - 2,
                330,
                10,
                GREEN_PALE,
            )

            if count:
                self.rect(
                    125,
                    self.y - 2,
                    330 * count / max_count,
                    10,
                    RISK_COLORS[level],
                )

            self.text(
                465,
                self.y + 1,
                str(count),
                7.5,
                True,
                TEXT_DARK,
            )

            self.y -= 23

        self.paragraph(
            f"Total saved findings: {total}",
            8,
            TEXT_MUTED,
        )

        # Keep the following table header clear of the total-findings text.
        self.y -= 25

    def finish(self):
        if self.commands:
            self._finish_page()
        return self.pages


# ================================================================
# PDF REPORT CONTENT
# ================================================================

def _build_pdf_pages(report: dict) -> list[list[str]]:
    layout = _PDFLayout()

    document = report.get("document", {})
    extraction = report.get("extraction", {})
    analysis = report.get("financial_analysis", {})
    red_flags = report.get("red_flag_analysis", {})

    risk_summary = red_flags.get("summary", {})
    raw_result = extraction.get("raw_result", {})
    metrics = extraction.get("metrics", [])

    company = document.get("company_name") or "Company not identified"
    filename = document.get("filename") or "Unknown document"

    # Cover heading
    layout.y -= 12

    layout.text(
        48,
        layout.y,
        "COMPREHENSIVE",
        20,
        True,
        GREEN_DARK,
    )

    layout.y -= 27

    layout.text(
        48,
        layout.y,
        "FINANCIAL ANALYSIS REPORT",
        16,
        True,
        GREEN_EMERALD,
    )

    layout.y -= 35

    # Large green identity panel
    layout.rect(
        42,
        layout.y - 70,
        511,
        80,
        GREEN_DARK,
    )

    layout.rect(
        42,
        layout.y - 70,
        7,
        80,
        GREEN_EMERALD,
    )

    company_display = str(company)
    if len(company_display) > 66:
        company_display = company_display[:63] + "..."

    layout.text(
        58,
        layout.y - 17,
        "COMPANY / ENTITY",
        7,
        True,
        GREEN_MINT,
    )

    layout.text(
        58,
        layout.y - 39,
        company_display,
        13,
        True,
        WHITE,
    )

    file_display = str(filename)
    if len(file_display) > 88:
        file_display = file_display[:85] + "..."

    layout.text(
        58,
        layout.y - 59,
        f"Document: {file_display}",
        8,
        False,
        GREEN_MINT,
    )

    layout.y -= 94

    generated = report.get("generated_at", "Not available")

    if generated and generated != "Not available":
        try:
            generated = datetime.fromisoformat(
                str(generated).replace("Z", "+00:00")
            ).strftime("%d %b %Y, %H:%M UTC")
        except (ValueError, TypeError):
            pass

    layout.paragraph(
        f"Generated: {generated}",
        8,
        TEXT_MUTED,
    )

    layout.paragraph(
        f"Extraction status: {extraction.get('status') or 'Not available'}",
        8,
        TEXT_MUTED,
    )

    layout.paragraph(
        f"Document status: {document.get('status') or 'Not available'}",
        8,
        TEXT_MUTED,
    )

    # KPI cards: only actual extracted values
    kpis = []

    for label in ("Revenue", "Net Profit", "Operating Expenses"):
        metric = _metric_value_for_kpi(metrics, label)

        if metric:
            kpis.append((
                label,
                _money_display(metric),
                str(metric.get("fiscal_period") or "Latest available"),
            ))

    layout.kpi_cards(kpis)

    # 1. Executive Summary
    layout.section("1. Executive Summary")

    for item in report.get("executive_summary", []):
        layout.paragraph(f"- {item}", 8.8)

    # 2. Key Financials
    layout.section("2. Key Financials")

    metric_rows = []

    for metric in metrics:
        label = metric.get("metric", "Metric")
        period = metric.get("fiscal_period") or "-"
        value = _format_number(metric.get("value"))
        unit = metric.get("unit") or ""

        if label == "Profit Margin":
            value = _percentage_display(metric.get("value"))
            unit = ""
        elif label in ("Current Ratio", "Debt-to-Equity"):
            value = f"{value}x"
            unit = ""

        page = metric.get("page_number")
        source = f"Page {page}" if page is not None else "Not supplied"

        metric_rows.append([
            str(label),
            str(period),
            str(metric.get("statement_basis") or "Not specified").replace("_", " ").title(),
            f"{value} {unit}".strip(),
            source,
        ])

    if metric_rows:
        layout.table(
            ["Metric", "Period", "Basis", "Value", "Source"],
            metric_rows,
            [112, 62, 82, 155, 100],
        )
    else:
        layout.paragraph("No non-null financial metrics were found.")

    # 3. Revenue Trend
    layout.section("3. Revenue Trend")

    trend = analysis.get("revenue_trend", {})
    if not isinstance(trend, dict):
        trend = {}

    # Chart from the original extracted metric rows, not the separately
    # normalized trend series. This prevents a report table in INR crores
    # from being paired with chart values converted to INR millions.
    revenue_items = _normalize_metric_items(
        "Revenue", raw_result.get("revenue")
    )
    consolidated_items = [
        item for item in revenue_items
        if str(item.get("statement_basis") or "").strip().lower() == "consolidated"
    ]
    if consolidated_items:
        revenue_items = consolidated_items
    elif revenue_items:
        available_bases = {
            str(item.get("statement_basis") or "").strip().lower()
            for item in revenue_items
        }
        if len(available_bases) > 1:
            revenue_items = []

    unit_groups = {}
    for item in revenue_items:
        unit_groups.setdefault(str(item.get("unit") or "").strip(), []).append(item)
    if len(unit_groups) == 1:
        revenue_items = next(iter(unit_groups.values()))
    elif unit_groups:
        # Prefer no chart over silently mixing currencies/scales.
        revenue_items = []

    revenue_items = sorted(
        revenue_items,
        key=lambda item: str(item.get("fiscal_period") or ""),
    )
    labels = [str(item.get("fiscal_period") or "Period") for item in revenue_items]
    vals = [item["value"] for item in revenue_items]

    if len(revenue_items) >= 2:
        unit_label = revenue_items[0].get("unit") or "reported units"
        layout.table(
            ["Fiscal Period", f"Revenue ({unit_label})"],
            [[label, _format_number(value)] for label, value in zip(labels, vals)],
            [180, 331],
        )
        layout.line_chart(labels, vals, "Revenue over reported periods")
    else:
        layout.paragraph(
            "A revenue trend chart was not generated because at least two "
            "period-aligned values with the same verified unit and statement "
            "basis were not available."
        )

    direction = trend.get("direction")
    change = _number(trend.get("percentage_change"))
    if direction:
        sentence = f"Direction: {str(direction).capitalize()}."
        if change is not None:
            sentence += f" Overall percentage change: {change:.2f}%."
        layout.paragraph(sentence, 8)

    # 4. Balance Sheet Snapshot
    layout.section("4. Balance Sheet Snapshot")

    balance_candidates = {}
    for key, label in (
        ("total_assets", "Total Assets"),
        ("total_liabilities", "Total Liabilities"),
        ("liabilities", "Total Liabilities"),
        ("shareholders_equity", "Shareholders' Equity"),
    ):
        source_key = "liabilities" if key == "total_liabilities" and not raw_result.get(key) else key
        items = _normalize_metric_items(label, raw_result.get(source_key))
        if items:
            balance_candidates[label] = items

    # A balance-sheet snapshot is meaningful only when every plotted value
    # shares one reporting period and one statement basis.
    common_pairs = None
    for items in balance_candidates.values():
        pairs = {
            (
                str(item.get("fiscal_period") or ""),
                str(item.get("statement_basis") or "").strip().lower(),
            )
            for item in items
            if item.get("fiscal_period") and item.get("statement_basis")
        }
        common_pairs = pairs if common_pairs is None else common_pairs & pairs
    if common_pairs:
        consolidated_pairs = [pair for pair in common_pairs if pair[1] == "consolidated"]
        selected_pair = max(consolidated_pairs or list(common_pairs), key=lambda pair: pair[0])
        balance_items = []
        for label, items in balance_candidates.items():
            match = [
                item for item in items
                if (str(item.get("fiscal_period") or ""),
                    str(item.get("statement_basis") or "").strip().lower()) == selected_pair
            ]
            if len(match) == 1:
                balance_items.append((label, match[0]["value"]))
    else:
        balance_items = []

    if len(balance_items) >= 2:
        layout.comparison_chart(balance_items)

    elif balance_items:
        layout.paragraph(
            "Only one comparable balance-sheet category was extracted. "
            "A comparison chart requires at least two values."
        )

        layout.table(
            ["Metric", "Value"],
            [
                [label, _format_number(value)]
                for label, value in balance_items
            ],
            [250, 261],
        )

    else:
        layout.paragraph(
            "A balance-sheet snapshot was not generated because asset, "
            "liability and equity values did not share a verified reporting "
            "period and statement basis. No mixed-basis chart was produced."
        )

    # 5. Financial Ratios
    layout.section("5. Key Financial Ratios")

    ratios = analysis.get("ratios", {})
    ratio_rows = []

    for key, label in (
        ("profit_margin", "Profit Margin"),
        ("current_ratio", "Current Ratio"),
        ("debt_to_equity", "Debt-to-Equity"),
    ):
        value = _number(ratios.get(key))

        if value is None:
            display = "Not available"
        elif key == "profit_margin":
            display = _percentage_display(value)
        else:
            display = f"{value:.2f}x"

        ratio_rows.append([label, display])

    layout.table(
        ["Ratio", "Value"],
        ratio_rows,
        [250, 261],
    )

    # 6. Missing Metrics
    layout.section("6. Metrics Not Available")

    missing = analysis.get("missing_metrics", [])

    if missing:
        layout.paragraph(
            "The following metrics were not present in the saved extraction. "
            "They have not been estimated or replaced with zero.",
            8,
        )

        for item in missing:
            layout.paragraph(f"- {item}", indent=8, size=8)
    else:
        layout.paragraph("No missing metric categories were reported.")

    # 7. Red Flag Analysis
    layout.section("7. Red Flag Analysis")

    layout.risk_bars(risk_summary)

    layout.table(
        ["Risk Level", "Findings"],
        [
            [level.capitalize(), str(risk_summary.get(level, 0))]
            for level in SEVERITIES
        ] + [
            ["Total", str(risk_summary.get("total_findings", 0))]
        ],
        [250, 261],
    )

    findings = red_flags.get("findings", [])

    if findings:
        for index, finding in enumerate(findings, 1):
            layout.ensure(45)

            severity = str(
                finding.get("severity", "low")
            ).upper()

            title = (
                finding.get("title")
                or finding.get("name")
                or finding.get("rule")
                or "Finding"
            )

            layout.paragraph(
                f"{index}. [{severity}] {title}",
                8.5,
                GREEN_DARK,
            )

            explanation = (
                finding.get("explanation")
                or finding.get("description")
                or finding.get("reason")
                or finding.get("message")
            )

            if explanation:
                layout.paragraph(
                    f"Details: {explanation}",
                    indent=10,
                    size=8,
                )

            page = finding.get("page_number", finding.get("page"))

            if page is not None:
                layout.paragraph(
                    f"Source page: {page}",
                    indent=10,
                    size=8,
                )

            evidence = (
                finding.get("evidence")
                or finding.get("source_text")
            )

            if evidence:
                layout.paragraph(
                    f"Evidence: {evidence}",
                    indent=10,
                    size=8,
                )

            follow_up = finding.get("recommended_follow_up")

            if follow_up:
                layout.paragraph(
                    f"Recommended follow-up: {follow_up}",
                    indent=10,
                    size=8,
                )
    else:
        layout.paragraph("No saved red-flag findings are available.")

    # 8. Company Comparison
    layout.section("8. Company Comparison")

    comparison = report.get("company_comparison", {})
    comparison_items = (
        comparison.get("comparisons", [])
        if isinstance(comparison, dict) else []
    )

    if comparison_items:
        layout.comparison_attachment_card()
    else:
        layout.paragraph(
            "No company comparison PDF is attached. Run the Comparison Agent "
            "with at least two eligible reports to generate one.",
            8,
        )

    # 9. Outlook (historical signals only; no unsupported forecast)
    layout.section("9. Outlook")
    outlook = report.get("outlook", {})
    outlook_trend = outlook.get("revenue_trend", {}) if isinstance(outlook, dict) else {}
    trend_periods = outlook_trend.get("periods", []) if isinstance(outlook_trend, dict) else []
    trend_change = _number(outlook_trend.get("percentage_change")) if isinstance(outlook_trend, dict) else None
    if trend_periods and trend_change is not None:
        layout.paragraph(
            f"Historical revenue movement across {', '.join(str(x) for x in trend_periods)}: {trend_change:.2f}%. "
            "This is a backward-looking observation, not a forecast.",
            8,
        )
    else:
        layout.paragraph(
            "A reliable historical revenue trend was not available. No forward forecast is produced.",
            8,
        )
    if findings:
        layout.paragraph(
            f"Risk context: {len(findings)} saved red-flag finding(s) should be reviewed before drawing an outlook.",
            8,
        )
    else:
        layout.paragraph("No saved red-flag findings were available for outlook context.", 8)

    # 10. Source Evidence
    layout.section("10. Source Evidence and Citations")

    cited_metrics = [
        metric for metric in metrics
        if (
            metric.get("page_number") is not None
            or metric.get("evidence")
        )
    ]

    if cited_metrics:
        for metric in cited_metrics:
            layout.ensure(35)

            label = metric.get("metric", "Metric")
            period = metric.get("fiscal_period") or ""
            page = metric.get("page_number")
            evidence = metric.get("evidence")

            layout.paragraph(
                f"{label} {period} - Source page: "
                f"{page if page is not None else 'Not supplied'}",
                8,
            )

            if evidence:
                layout.paragraph(
                    f"Evidence: {evidence}",
                    8,
                    indent=10,
                )
    else:
        layout.paragraph(
            "No source-page evidence was supplied by the extraction agent."
        )

    # 11. Report Limitations
    layout.section("11. Report Limitations")

    for limitation in report.get("limitations", []):
        layout.paragraph(f"- {limitation}", 8)

    layout.paragraph(
        "Important: Automated extraction results should be reviewed "
        "against the cited pages of the original financial document "
        "before business, investment or compliance use.",
        8,
    )

    layout.y -= 8

    layout.rect(42, layout.y - 5, 511, 25, GREEN_DARK)
    layout.text(
        225,
        layout.y + 3,
        "END OF REPORT",
        9,
        True,
        WHITE,
    )

    pages = layout.finish()
    if isinstance(report, dict):
        report["_comparison_card_position"] = layout.comparison_card_position
    return pages


# ================================================================
# PDF FILE GENERATION
# ================================================================

def build_report_pdf(report: dict) -> bytes:
    """
    Generate a readable multi-page PDF without external dependencies.
    """

    pages = _build_pdf_pages(report)
    objects: list[bytes] = []

    def add_object(content: bytes) -> int:
        objects.append(content)
        return len(objects)

    catalog_id = add_object(b"")
    pages_id = add_object(b"")

    regular_font_id = add_object(
        b"<< /Type /Font /Subtype /Type1 "
        b"/BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>"
    )

    bold_font_id = add_object(
        b"<< /Type /Font /Subtype /Type1 "
        b"/BaseFont /Helvetica-Bold "
        b"/Encoding /WinAnsiEncoding >>"
    )

    page_ids = []

    for page_commands in pages:
        stream = "\n".join(page_commands).encode(
            "latin-1",
            errors="replace",
        )

        content_id = add_object(
            b"<< /Length "
            + str(len(stream)).encode("ascii")
            + b" >>\nstream\n"
            + stream
            + b"\nendstream"
        )

        page_id = add_object(
            (
                f"<< /Type /Page "
                f"/Parent {pages_id} 0 R "
                f"/MediaBox [0 0 595 842] "
                f"/Resources << /Font << "
                f"/F1 {regular_font_id} 0 R "
                f"/F2 {bold_font_id} 0 R "
                f">> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")
        )

        page_ids.append(page_id)

    kids = " ".join(
        f"{page_id} 0 R"
        for page_id in page_ids
    )

    objects[catalog_id - 1] = (
        f"<< /Type /Catalog "
        f"/Pages {pages_id} 0 R >>"
    ).encode("ascii")

    objects[pages_id - 1] = (
        f"<< /Type /Pages "
        f"/Kids [{kids}] "
        f"/Count {len(page_ids)} >>"
    ).encode("ascii")

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]

    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii"))
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")

    xref_offset = len(pdf)

    pdf.extend(
        f"xref\n0 {len(objects) + 1}\n".encode("ascii")
    )
    pdf.extend(b"0000000000 65535 f \n")

    for offset in offsets[1:]:
        pdf.extend(
            f"{offset:010d} 00000 n \n".encode("ascii")
        )

    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} "
            f"/Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF"
        ).encode("ascii")
    )

    return bytes(pdf)
