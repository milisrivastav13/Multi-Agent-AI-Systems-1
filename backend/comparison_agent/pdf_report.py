from __future__ import annotations

from io import BytesIO
from datetime import datetime, timezone
from typing import Any
import re
import html

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.graphics.shapes import Drawing, String, Rect, Line
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    KeepTogether, HRFlowable
)


# ---------------------------------------------------------
# FINSIGHT AI - PROFESSIONAL COMPARISON REPORT
# ---------------------------------------------------------

NAVY = colors.HexColor("#10243A")
NAVY2 = colors.HexColor("#1B3855")
TEAL = colors.HexColor("#0B8F83")
INK = colors.HexColor("#111827")
BODY = colors.HexColor("#202B38")
MUTED = colors.HexColor("#526174")
PALE = colors.HexColor("#F3F6F9")
BORDER = colors.HexColor("#D5DEE7")
WHITE = colors.white
AMBER = colors.HexColor("#9A6415")
PALE_AMBER = colors.HexColor("#FFF7E8")


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default

    if isinstance(value, bool):
        return "Yes" if value else "No"

    if isinstance(value, (dict, list, tuple)):
        return str(value) if value else default

    value = re.sub(r"\s+", " ", str(value)).strip()
    return value if value else default


def _esc(value: Any, default: str = "") -> str:
    return html.escape(_text(value, default), quote=False)


def _p(value: Any, style, default: str = "") -> Paragraph:
    return Paragraph(_esc(value, default), style)


def _number(value: Any) -> str:
    if value is None or value == "":
        return ""

    try:
        number = float(value)
        return (
            f"{number:,.0f}"
            if number.is_integer()
            else f"{number:,.2f}"
        )
    except (TypeError, ValueError):
        return _text(value)


def _period(item: dict) -> str:
    return _text(item.get("fiscal_period"))


def _basis(item: dict) -> str:
    return _text(item.get("statement_basis"))


def _valid_metric_values(metric: dict) -> list:
    """Return only complete, numeric, unambiguous observations."""
    valid = []
    seen = set()
    rejected = {"unknown", "n/a", "na", "none", "null", "not available",
                "unavailable", "not specified", "unspecified", "?"}

    for item in _list(metric.get("values")):
        if not isinstance(item, dict) or item.get("available") is False:
            continue

        period = _period(item).strip()
        basis = _basis(item).strip()
        unit = _text(item.get("normalized_unit") or item.get("unit")).strip()

        if not period or not basis or not unit:
            continue

        period_lower = period.casefold()
        basis_lower = basis.casefold()
        unit_lower = unit.casefold()

        # Reject placeholders anywhere in the field, not just exact matches.
        if any(token in field for field in (period_lower, basis_lower, unit_lower)
               for token in rejected):
            continue

        # Accept only identifiable fiscal periods.
        if not re.search(
            r"\b(?:FY\s*)?(?:19|20)\d{2}\b|"
            r"\bQ[1-4]\s*(?:FY\s*)?(?:19|20)\d{2}\b",
            period,
            re.IGNORECASE,
        ):
            continue

        # Reporting basis must be explicitly identifiable.
        if not any(token in basis_lower for token in ("standalone", "consolidated")):
            continue

        raw = item.get("normalized_value")
        if raw is None:
            raw = item.get("value")

        if isinstance(raw, bool) or raw is None:
            continue

        try:
            number = float(str(raw).replace(",", "").replace(" ", ""))
        except (TypeError, ValueError, OverflowError):
            continue

        if number != number or number in (float("inf"), float("-inf")):
            continue

        company = _text(item.get("company_name")).casefold()
        key = (company, period.casefold(), basis.casefold(),
               unit.casefold(), number)

        if key in seen:
            continue

        seen.add(key)
        valid.append(item)

    return valid


def _metric_name(metric: dict) -> str:
    return _text(metric.get("metric_name"), "Financial metric")


def _styles():
    base = getSampleStyleSheet()

    return {
        "cover_brand": ParagraphStyle(
            "FSBrand",
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=14,
            textColor=colors.HexColor("#72DED0"),
        ),

        "cover_title": ParagraphStyle(
            "FSCoverTitle",
            fontName="Helvetica-Bold",
            fontSize=27,
            leading=33,
            textColor=WHITE,
            alignment=TA_LEFT,
            spaceAfter=9,
        ),

        "cover_sub": ParagraphStyle(
            "FSCoverSub",
            fontName="Helvetica",
            fontSize=10,
            leading=15,
            textColor=colors.HexColor("#E3EBF3"),
        ),

        "h1": ParagraphStyle(
            "FSH1",
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=19,
            textColor=NAVY,
            spaceBefore=5,
            spaceAfter=5,
        ),

        "h2": ParagraphStyle(
            "FSH2",
            fontName="Helvetica-Bold",
            fontSize=10.5,
            leading=14,
            textColor=NAVY2,
            spaceBefore=6,
            spaceAfter=4,
        ),

        "body": ParagraphStyle(
            "FSBody",
            fontName="Helvetica",
            fontSize=9,
            leading=13,
            textColor=INK,
            spaceAfter=4,
        ),

        "small": ParagraphStyle(
            "FSSmall",
            fontName="Helvetica",
            fontSize=7.5,
            leading=10,
            textColor=MUTED,
        ),

        "table": ParagraphStyle(
            "FSTable",
            fontName="Helvetica",
            fontSize=7.5,
            leading=10,
            textColor=INK,
        ),

        "table_head": ParagraphStyle(
            "FSTableHead",
            fontName="Helvetica-Bold",
            fontSize=7.3,
            leading=9,
            textColor=WHITE,
        ),

        "kpi_label": ParagraphStyle(
            "FSKpiLabel",
            fontName="Helvetica-Bold",
            fontSize=6.8,
            leading=9,
            textColor=MUTED,
        ),

        "kpi_value": ParagraphStyle(
            "FSKpiValue",
            fontName="Helvetica-Bold",
            fontSize=16,
            leading=19,
            textColor=NAVY,
        ),

        "callout": ParagraphStyle(
            "FSCallout",
            fontName="Helvetica",
            fontSize=8.3,
            leading=12,
            textColor=INK,
        ),
    }


def _header_footer(canvas, doc):
    canvas.saveState()

    width, height = A4

    if doc.page > 1:
        canvas.setFillColor(NAVY)
        canvas.rect(
            0,
            height - 11 * mm,
            width,
            11 * mm,
            fill=1,
            stroke=0,
        )

        canvas.setFillColor(WHITE)
        canvas.setFont("Helvetica-Bold", 7.5)
        canvas.drawString(
            16 * mm,
            height - 7.3 * mm,
            "FINSIGHT AI",
        )

        canvas.setFont("Helvetica", 7)
        canvas.drawRightString(
            width - 16 * mm,
            height - 7.3 * mm,
            "FINANCIAL COMPARISON REPORT",
        )

    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.5)
    canvas.line(
        16 * mm,
        13 * mm,
        width - 16 * mm,
        13 * mm,
    )

    canvas.setFillColor(MUTED)
    canvas.setFont("Helvetica", 6.8)

    canvas.drawString(
        16 * mm,
        8.5 * mm,
        "Confidential | Evidence-based financial analysis",
    )

    canvas.drawRightString(
        width - 16 * mm,
        8.5 * mm,
        f"Page {doc.page}",
    )

    canvas.restoreState()


def _section(title: str, styles):
    return [
        Paragraph(_esc(title), styles["h1"]),
        HRFlowable(
            width="100%",
            thickness=1.2,
            color=TEAL,
            spaceAfter=3 * mm,
        ),
        Spacer(1, 1.5 * mm),
    ]


def _kpi(label: str, value: str, styles, accent=TEAL):
    content = [
        Paragraph(_esc(label.upper()), styles["kpi_label"]),
        Spacer(1, 1.2 * mm),
        Paragraph(_esc(value), styles["kpi_value"]),
    ]

    table = Table(
        [[content]],
        colWidths=[39 * mm],
    )

    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PALE),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
        ("LINEBEFORE", (0, 0), (0, -1), 2.5, accent),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))

    return table


def _warning(text: Any, styles):
    table = Table(
        [[Paragraph(_esc(text), styles["callout"])]],
        colWidths=[178 * mm],
    )

    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PALE_AMBER),
        ("BOX", (0, 0), (-1, -1), 0.5,
         colors.HexColor("#E8D7B5")),
        ("LINEBEFORE", (0, 0), (0, -1), 2.5, AMBER),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))

    return table


def _metric_table(metric: dict, styles):
    observations = []

    for item in _valid_metric_values(metric):
        raw_value = item.get("normalized_value")

        unit = _text(item.get("normalized_unit"))

        if raw_value is None:
            raw_value = item.get("value")

        if not unit:
            unit = _text(item.get("unit"))

        if raw_value is None:
            continue

        currency = _text(item.get("currency"))

        unit_display = " ".join(
            part for part in (currency, unit) if part
        )

        # Avoid duplicate currency, e.g. INR INR crores.
        if currency and unit_display.startswith(currency + " "):
            remaining = unit_display[len(currency) + 1:]
            if remaining.startswith(currency + " "):
                unit_display = remaining

        page = item.get("page_number")

        citation = item.get("citation")

        if isinstance(citation, dict):
            page = (
                citation.get("page_number")
                or citation.get("page")
                or page
            )

        observations.append({
            "company": _text(item.get("company_name")),
            "period": _period(item),
            "value": _number(raw_value),
            "unit": unit_display,
            "basis": _basis(item),
            "source": f"p. {page}" if page not in (None, "") else "",
        })

    if not observations:
        return None

    columns = [
        ("Company", "company"),
        ("Period", "period"),
        ("Value", "value"),
        ("Unit", "unit"),
        ("Basis", "basis"),
        ("Source", "source"),
    ]

    # Hide columns that contain no actual data.
    columns = [
        (label, key)
        for label, key in columns
        if any(row[key] for row in observations)
    ]

    widths_by_key = {
        "company": 39,
        "period": 23,
        "value": 27,
        "unit": 32,
        "basis": 34,
        "source": 18,
    }

    total = sum(
        widths_by_key[key]
        for _, key in columns
    )

    widths = [
        178 * widths_by_key[key] / total
        for _, key in columns
    ]

    rows = [[
        Paragraph(_esc(label), styles["table_head"])
        for label, _ in columns
    ]]

    for observation in observations:
        rows.append([
            Paragraph(
                _esc(observation[key]),
                styles["table"],
            )
            for _, key in columns
        ])

    table = Table(
        rows,
        colWidths=[width * mm for width in widths],
        repeatRows=1,
        hAlign="LEFT",
    )

    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY2),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, PALE]),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))

    return table



def _trend_chart(metric: dict):
    """Build a chart only when observations are directly comparable."""
    name = _metric_name(metric).lower()
    if not any(term in name for term in ("revenue", "net profit")):
        return None

    observations = []
    for item in _valid_metric_values(metric):
        period = _period(item)
        unit = _text(item.get("normalized_unit") or item.get("unit"))
        currency = _text(item.get("currency"))
        basis = _basis(item)
        raw = item.get("normalized_value")
        if raw is None:
            raw = item.get("value")

        if not period or not unit or raw in (None, ""):
            continue
        try:
            number = float(str(raw).replace(",", "").replace(" ", ""))
        except (TypeError, ValueError):
            continue

        if number < 0:
            continue
        observations.append((period, number, unit, currency, basis))

    if len(observations) < 2:
        return None

    # Do not plot duplicate periods or mix units, currencies or bases.
    periods = [row[0] for row in observations]
    if len(periods) != len(set(periods)):
        return None

    signatures = {(row[2], row[3], row[4]) for row in observations}
    if len(signatures) != 1:
        return None

    observations.sort(key=lambda row: row[0])
    values = [row[1] for row in observations]
    maximum = max(values)
    if maximum <= 0:
        return None

    width, height = 500, 145
    drawing = Drawing(width, height)
    left, right, bottom, top = 52, 485, 32, 112
    plot_width = right - left
    slot = plot_width / len(observations)
    bar_width = min(42, slot * 0.52)

    drawing.add(String(
        0, 130, "PERIOD-WISE PERFORMANCE",
        fontName="Helvetica-Bold", fontSize=8,
        fillColor=NAVY2
    ))
    drawing.add(Line(
        left, bottom, right, bottom,
        strokeColor=BORDER, strokeWidth=0.8
    ))

    for index, (period, value, unit, currency, basis) in enumerate(observations):
        bar_height = (value / maximum) * (top - bottom)
        x = left + index * slot + (slot - bar_width) / 2

        drawing.add(Rect(
            x, bottom, bar_width, bar_height,
            fillColor=TEAL if index == len(observations) - 1 else NAVY2,
            strokeColor=None
        ))
        drawing.add(String(
            x + bar_width / 2, bottom + bar_height + 5,
            _number(value),
            textAnchor="middle", fontName="Helvetica-Bold",
            fontSize=7, fillColor=INK
        ))
        drawing.add(String(
            x + bar_width / 2, 15, period,
            textAnchor="middle", fontName="Helvetica",
            fontSize=8, fillColor=BODY
        ))

    unit_label = observations[0][2]
    currency_label = observations[0][3]
    label = " | ".join(part for part in (currency_label, unit_label) if part)
    if label:
        drawing.add(String(
            left, 0, label,
            fontName="Helvetica", fontSize=7, fillColor=MUTED
        ))

    return drawing


def build_comparison_report_pdf(comparison: dict) -> bytes:
    """
    Generate a compact professional comparison PDF.
    Only actual available data is displayed.
    """

    if not isinstance(comparison, dict):
        raise TypeError("Comparison result must be a dictionary.")

    styles = _styles()

    metrics = [
        metric
        for metric in _list(comparison.get("comparisons"))
        if isinstance(metric, dict) and _valid_metric_values(metric)
    ]

    companies = list(dict.fromkeys(
        _text(company)
        for company in _list(comparison.get("companies"))
        if _text(company)
    ))

    document_ids = list(dict.fromkeys(
        _text(document_id)
        for document_id in _list(comparison.get("document_ids"))
        if _text(document_id)
    ))

    warnings = [
        _text(warning)
        for warning in _list(comparison.get("warnings"))
        if _text(warning)
    ]

    available_values = [
        value
        for metric in metrics
        for value in _valid_metric_values(metric)
    ]

    periods = sorted({
        _period(value)
        for value in available_values
        if _period(value)
    })

    company_count = len(companies)
    period_count = len(periods)
    report_count = len(document_ids)

    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=17 * mm,
        bottomMargin=19 * mm,
        title="FinSight AI - Financial Comparison Report",
        author="FinSight AI",
        subject="Evidence-based financial comparison",
    )

    story = []

    # -----------------------------------------------------
    # COVER PAGE
    # -----------------------------------------------------

    cover_content = [
        Spacer(1, 8 * mm),

        Paragraph(
            "FINSIGHT AI  /  FINANCIAL INTELLIGENCE",
            styles["cover_brand"],
        ),

        Spacer(1, 13 * mm),

        Paragraph(
            "Financial Performance<br/>Comparison Report",
            styles["cover_title"],
        ),

        Paragraph(
            "A structured review of reported financial metrics, "
            "reporting periods and source evidence.",
            styles["cover_sub"],
        ),

        Spacer(1, 13 * mm),
    ]

    if companies:
        cover_content.append(
            Paragraph(
                "<b>REPORTING ENTITIES</b><br/>"
                + _esc(" | ".join(companies)),
                styles["cover_sub"],
            )
        )
        cover_content.append(Spacer(1, 4 * mm))

    if periods:
        cover_content.append(
            Paragraph(
                "<b>REPORTING PERIODS</b><br/>"
                + _esc(", ".join(periods)),
                styles["cover_sub"],
            )
        )
        cover_content.append(Spacer(1, 4 * mm))

    cover_content.extend([
        Spacer(1, 10 * mm),

        HRFlowable(
            width="100%",
            thickness=0.6,
            color=colors.HexColor("#54718D"),
        ),

        Spacer(1, 5 * mm),

        Paragraph(
            "Prepared "
            + datetime.now(timezone.utc).strftime(
                "%d %B %Y  |  %H:%M UTC"
            ),
            styles["cover_sub"],
        ),

        Spacer(1, 7 * mm),
    ])

    cover = Table(
        [[cover_content]],
        colWidths=[178 * mm],
    )

    cover.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("BOX", (0, 0), (-1, -1), 0, NAVY),
        ("LEFTPADDING", (0, 0), (-1, -1), 13 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 13 * mm),
        ("TOPPADDING", (0, 0), (-1, -1), 7 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7 * mm),
    ]))

    story.extend([
        Spacer(1, 10 * mm),
        cover,
        Spacer(1, 8 * mm),
    ])

    # -----------------------------------------------------
    # KPI CARDS
    # -----------------------------------------------------

    kpis = []

    if company_count:
        kpis.append(
            _kpi("Companies compared", str(company_count), styles)
        )

    if period_count:
        kpis.append(
            _kpi("Reporting periods", str(period_count), styles, NAVY2)
        )

    if report_count:
        kpis.append(
            _kpi("Source reports", str(report_count), styles)
        )

    if available_values:
        kpis.append(
            _kpi(
                "Data observations",
                str(len(available_values)),
                styles,
                NAVY2,
            )
        )

    if kpis:
        story.append(
            Table(
                [kpis],
                colWidths=[
                    178 * mm / len(kpis)
                ] * len(kpis),
                style=TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 1),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ]),
            )
        )

    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph(
        "Figures are presented as returned by the comparison engine. "
        "Missing values are not estimated, filled or treated as zero.",
        styles["body"],
    ))

    # -----------------------------------------------------
    # EXECUTIVE SUMMARY
    # -----------------------------------------------------

    story.extend(
        _section("Executive Summary", styles)
    )

    if company_count == 1 and period_count > 1:
        summary = (
            f"The analysis covers {companies[0]} "
            f"across {period_count} reporting periods."
        )

    elif company_count > 1:
        summary = (
            f"The analysis compares {company_count} "
            f"reporting entities."
        )

        if period_count:
            summary += (
                f" {period_count} reporting periods are "
                f"represented in the available observations."
            )

    elif company_count == 1:
        summary = f"The analysis covers {companies[0]}."

    else:
        summary = (
            "Reporting-entity names were not supplied "
            "in the comparison result."
        )

    if metrics:
        summary += (
            f" The comparison engine returned "
            f"{len(metrics)} financial metric groups."
        )

    story.append(
        Paragraph(_esc(summary), styles["body"])
    )

    # -----------------------------------------------------
    # FINANCIAL METRICS
    # -----------------------------------------------------

    visible_metrics = []

    for metric in metrics:
        table = _metric_table(metric, styles)

        if table is not None:
            visible_metrics.append((metric, table))

    if visible_metrics:
        story.extend(
            _section("Financial Metric Comparison", styles)
        )

        for metric, table in visible_metrics:
            block = [
                Paragraph(
                    _esc(_metric_name(metric)),
                    styles["h2"],
                ),
                table,
            ]

            story.append(KeepTogether(block))

            chart = _trend_chart(metric)
            if chart is not None:
                story.append(Spacer(1, 2 * mm))
                story.append(chart)

            story.append(Spacer(1, 3 * mm))

    # -----------------------------------------------------
    # DATA QUALITY NOTES
    # -----------------------------------------------------

    metric_warnings = [
        _text(warning)
        for metric in metrics
        for warning in _list(metric.get("warnings"))
        if _text(warning)
    ]

    all_warnings = list(dict.fromkeys(
        warnings + metric_warnings
    ))

    if False and all_warnings:
        story.extend(
            _section("Data Quality Notes", styles)
        )

        for warning in all_warnings:
            story.append(_warning(warning, styles))
            story.append(Spacer(1, 2 * mm))

    # -----------------------------------------------------
    # SOURCE EVIDENCE
    # -----------------------------------------------------

    evidence = []

    for metric in metrics:
        for value in _valid_metric_values(metric):

            citation = value.get("citation")
            page = value.get("page_number")
            raw_text = _text(value.get("raw_text"))

            citation_text = (
                _text(citation)
                if citation and not isinstance(citation, dict)
                else ""
            )

            if isinstance(citation, dict):
                citation_text = _text(
                    citation.get("reference")
                    or citation.get("source")
                    or citation.get("text")
                )

                page = (
                    citation.get("page_number")
                    or citation.get("page")
                    or page
                )

            if page not in (None, "") or citation_text or raw_text:
                evidence.append(
                    (metric, value, page, citation_text, raw_text)
                )

    if evidence:
        story.extend(
            _section("Source Evidence", styles)
        )

        for metric, value, page, citation_text, raw_text in evidence:

            details = []

            if value.get("company_name"):
                details.append(
                    "Entity: " + _text(value.get("company_name"))
                )

            if _period(value):
                details.append(
                    "Period: " + _period(value)
                )

            if page not in (None, ""):
                details.append(
                    "Source page: " + _text(page)
                )

            if _basis(value):
                details.append(
                    "Basis: " + _basis(value)
                )

            block = [
                Paragraph(
                    _esc(_metric_name(metric)),
                    styles["h2"],
                )
            ]

            if details:
                block.append(
                    Paragraph(
                        _esc("  |  ".join(details)),
                        styles["small"],
                    )
                )

            if raw_text:
                block.append(
                    Paragraph(
                        "<b>Extracted text:</b> " + _esc(raw_text),
                        styles["small"],
                    )
                )

            if citation_text:
                block.append(
                    Paragraph(
                        "<b>Citation:</b> " + _esc(citation_text),
                        styles["small"],
                    )
                )

            block.append(Spacer(1, 2 * mm))
            story.append(KeepTogether(block))

    # -----------------------------------------------------
    # RELEVANT INTERPRETATION NOTES ONLY
    # -----------------------------------------------------

    has_missing_period = any(
        not _period(value)
        for value in available_values
    )

    has_missing_basis = any(
        not _basis(value)
        for value in available_values
    )

    if False and (has_missing_period or has_missing_basis):
        story.extend(
            _section("Interpretation Notes", styles)
        )

        if has_missing_period:
            story.append(
                Paragraph(
                    "• Some observations do not include "
                    "a verified fiscal period.",
                    styles["body"],
                )
            )

        if has_missing_basis:
            story.append(
                Paragraph(
                    "• Some observations do not specify "
                    "standalone or consolidated reporting basis.",
                    styles["body"],
                )
            )

    # No forced page breaks. ReportLab paginates content naturally.
    doc.build(
        story,
        onFirstPage=_header_footer,
        onLaterPages=_header_footer,
    )

    return buffer.getvalue()
