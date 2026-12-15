"""Deterministic financial comparison over persisted extraction results."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any, Optional

from backend.database.db import (
    get_document_by_id,
    get_financial_extraction,
)

from .models import (
    ComparisonDifference,
    ComparisonRequest,
    ComparisonResult,
    ComparisonValue,
    MetricComparison,
)

class ComparisonValidationError(ValueError):
    """Raised when a comparison request or persisted result is invalid."""


class ComparisonNotFoundError(ComparisonValidationError):
    """Raised when a requested document does not exist."""


class ComparisonUnavailableError(ComparisonValidationError):
    """Raised when a document's extraction cannot yet be compared."""


class ComparisonDatabaseError(ComparisonValidationError):
    """Raised when a database lookup itself fails."""


CORE_METRICS = (
    ("revenue", "Revenue"),
    ("expenses", "Expenses"),
    ("net_profit", "Net Profit"),
    ("total_assets", "Total Assets"),
    ("liabilities", "Total Liabilities"),
    ("ebitda", "EBITDA"),
)

RATIO_METRICS = (
    ("profit_margin", "Profit Margin"),
    ("current_ratio", "Current Ratio"),
    ("debt_to_equity", "Debt to Equity"),
)


def validate_request(request: ComparisonRequest) -> list[str]:
    """Validate document IDs without modifying or re-running extraction."""

    if not isinstance(request.document_ids, list):
        raise ComparisonValidationError("document_ids must be a list.")

    if len(request.document_ids) < 2:
        raise ComparisonValidationError(
            "At least two document IDs are required."
        )

    for document_id in request.document_ids:
        if not isinstance(document_id, str) or not document_id.strip():
            raise ComparisonValidationError(
                "Document IDs must be non-empty strings."
            )

    document_ids = [document_id.strip() for document_id in request.document_ids]

    if len(set(document_ids)) != len(document_ids):
        raise ComparisonValidationError(
            "Duplicate document IDs are not allowed."
        )

    return document_ids


def _canonical_period(period: Optional[Any]) -> Optional[str]:
    if period is None:
        return None
    text = str(period).strip()
    if not text:
        return None
    compact = re.sub(r"\s+", "", text).upper()
    compact = compact.replace("FISCAL", "FY")
    match = re.fullmatch(r"FY(\d{4})", compact)
    if match:
        return f"FY{match.group(1)}"
    return text


def _parse_unit(unit: Optional[str]) -> tuple[Optional[str], Optional[str], Optional[float]]:
    """Parse a currency/scale unit into currency, scale label, and multiplier."""

    if not unit:
        return None, None, None

    text = str(unit).strip()
    upper = text.upper()

    currency = None
    for code in ("USD", "EUR", "GBP", "INR", "JPY", "CNY", "AUD", "CAD"):
        if re.search(rf"\b{code}\b", upper) or upper.startswith(code):
            currency = code
            break

    if currency is None:
        # A bare dollar or yen symbol does not identify a unique currency.
        symbols = {"€": "EUR", "£": "GBP", "₹": "INR"}
        for symbol, code in symbols.items():
            if symbol in text:
                currency = code
                break

    scales = (
        ("trillion", 1_000_000_000_000.0),
        ("billion", 1_000_000_000.0),
        ("crore", 10_000_000.0),
        ("million", 1_000_000.0),
        ("lakh", 100_000.0),
        ("thousand", 1_000.0),
    )
    for scale_name, multiplier in scales:
        if re.search(rf"\b{scale_name.upper()}S?\b", upper):
            return currency, scale_name, multiplier

    if upper in {"USD", "EUR", "GBP", "INR", "JPY", "CNY", "AUD", "CAD"}:
        return currency, "units", 1.0

    return currency, None, None


def _safe_number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    try:
        number = float(str(value).replace(",", "").strip())
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _extract_result_payload(record: dict[str, Any]) -> dict[str, Any]:
    result = record.get("result")
    if not isinstance(result, dict):
        raise ComparisonUnavailableError(
            "The saved extraction result contains no valid result data."
        )
    payload_status = str(result.get("status", "")).strip().lower()
    if payload_status and payload_status != "completed":
        error = result.get("error")
        raise ComparisonUnavailableError(
            f"Financial extraction result status is {payload_status}"
            + (f": {error}" if error else "")
        )
    expected_fields = {field for field, _ in CORE_METRICS}
    if not expected_fields.intersection(result):
        raise ComparisonUnavailableError(
            "The saved extraction result does not contain financial metric data."
        )
    return result


async def _retrieve_prepared_inputs(
    document_ids: list[str],
) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    companies: list[str] = []
    payloads: list[dict[str, Any]] = []
    warnings: list[str] = []

    for document_id in document_ids:
        try:
            document = await get_document_by_id(document_id)
        except Exception as exc:
            raise ComparisonDatabaseError(
                f"Database retrieval failed for document {document_id}: {exc}"
            ) from exc

        if not document:
            raise ComparisonNotFoundError(
                f"Document not found: {document_id}"
            )

        try:
            extraction = await get_financial_extraction(document_id)
        except Exception as exc:
            raise ComparisonDatabaseError(
                f"Database retrieval failed for extraction {document_id}: {exc}"
            ) from exc

        if not extraction:
            raise ComparisonUnavailableError(
                f"Financial extraction result not found for document {document_id}"
            )

        status = str(extraction.get("status", "")).strip().lower()
        if status != "completed":
            error = extraction.get("error")
            detail = f": {error}" if error else ""
            raise ComparisonUnavailableError(
                f"Financial extraction is not successful for document "
                f"{document_id} (status: {status or 'missing'}{detail})"
            )

        payload = _extract_result_payload(extraction)
        company_name = payload.get("company_name")
        if not isinstance(company_name, str) or not company_name.strip():
            company_name = document.get("company_name")
        if not isinstance(company_name, str) or not company_name.strip():
            company_name = "Company details unavailable"

        companies.append(company_name)
        payloads.append(payload)

        extraction_errors = payload.get("extraction_errors", [])
        if not isinstance(extraction_errors, list):
            extraction_errors = []
            warnings.append(
                f"{company_name} ({document_id}) has malformed extraction warnings."
            )
        for error in extraction_errors:
            if isinstance(error, str) and error.strip():
                warnings.append(
                    f"{company_name} ({document_id}) extraction warning: {error}"
                )

    return companies, payloads, warnings


def _metric_entries(
    payload: dict[str, Any],
    field_name: str,
) -> list[dict[str, Any]]:
    entries = payload.get(field_name, [])
    if not isinstance(entries, list):
        return []

    unique_entries = []
    seen_entries = set()

    for entry in entries:
        if not isinstance(entry, dict):
            continue

        # Exact duplicate only: retain different periods, values,
        # source pages and evidence text for traceability.
        identity = tuple(
            (str(key), repr(value))
            for key, value in sorted(entry.items(), key=lambda item: str(item[0]))
        )

        if identity in seen_entries:
            continue

        seen_entries.add(identity)
        unique_entries.append(entry)

    return unique_entries


def _build_comparison_value(
    document_id: str,
    company_name: str,
    entry: dict[str, Any],
) -> ComparisonValue:
    value = _safe_number(entry.get("value"))
    unit = entry.get("unit")
    unit_text = str(unit).strip() if unit is not None and str(unit).strip() else None
    currency, _, multiplier = _parse_unit(unit_text)

    normalized_value = None
    normalized_unit = None
    if value is not None and currency and multiplier is not None:
        normalized_value = value * multiplier
        normalized_unit = f"{currency} base units"

    return ComparisonValue(
        document_id=document_id,
        company_name=company_name,
        fiscal_period=_canonical_period(entry.get("fiscal_period")),
        value=value,
        unit=unit_text,
        currency=currency,
        normalized_value=normalized_value,
        normalized_unit=normalized_unit,
        statement_basis=(
            str(entry.get("statement_basis")).strip().lower()
            if entry.get("statement_basis") is not None
            and str(entry.get("statement_basis")).strip()
            else None
        ),
        page_number=entry.get("page_number") or (entry.get("citation") or {}).get("page_number"),
        raw_text=entry.get("raw_text") or (entry.get("citation") or {}).get("text"),
        citation=entry.get("citation") if isinstance(entry.get("citation"), dict) else None,
        available=value is not None,
    )


def _period_key(period: Optional[str]) -> str:
    return period or "Unspecified period"


def _compare_core_metric(
    metric_name: str,
    field_name: str,
    document_ids: list[str],
    companies: list[str],
    payloads: list[dict[str, Any]],
) -> MetricComparison:
    by_document_period: dict[str, dict[str, list[ComparisonValue]]] = {}
    all_periods: set[str] = set()
    warnings: list[str] = []

    for index, document_id in enumerate(document_ids):
        period_map: dict[str, list[ComparisonValue]] = defaultdict(list)
        for entry in _metric_entries(payloads[index], field_name):
            comparison_value = _build_comparison_value(
                document_id,
                companies[index],
                entry,
            )
            period = comparison_value.fiscal_period or "Unspecified period"
            period_map[period].append(comparison_value)
            all_periods.add(period)
            if not comparison_value.available:
                warnings.append(
                    f"{metric_name} has a missing or invalid numeric value for "
                    f"{companies[index]} ({document_id}) in {_period_key(period)}."
                )
        by_document_period[document_id] = period_map

    values: list[ComparisonValue] = []
    differences: list[ComparisonDifference] = []

    for period in sorted(all_periods, key=lambda item: (item == "Unspecified period", item)):
        for index, document_id in enumerate(document_ids):
            period_values = by_document_period[document_id].get(period, [])
            if not period_values:
                value = ComparisonValue(
                    document_id=document_id,
                    company_name=companies[index],
                    fiscal_period=None if period == "Unspecified period" else period,
                    value=None,
                    available=False,
                )
                values.append(value)
            else:
                values.extend(period_values)

        missing_ids = [
            index
            for index, document_id in enumerate(document_ids)
            if not by_document_period[document_id].get(period)
        ]
        if missing_ids:
            missing = [
                f"{companies[index]} ({document_ids[index]})"
                for index in missing_ids
            ]
            warnings.append(
                f"{metric_name} is missing for {', '.join(missing)} "
                f"in {_period_key(period)}."
            )

        ambiguous_ids = [
            index
            for index, document_id in enumerate(document_ids)
            if len(by_document_period[document_id].get(period, [])) > 1
        ]
        if ambiguous_ids:
            ambiguous = [
                f"{companies[index]} ({document_ids[index]})"
                for index in ambiguous_ids
            ]
            warnings.append(
                f"{metric_name} has multiple values for "
                f"{', '.join(ambiguous)} in {_period_key(period)}; "
                "those values were not selected for comparison."
            )

        if period == "Unspecified period":
            warnings.append(
                f"{metric_name} values without a fiscal period were not compared."
            )
            continue

        for i in range(len(document_ids)):
            candidates_a = by_document_period[document_ids[i]].get(period, [])
            if len(candidates_a) != 1:
                continue
            value_a = candidates_a[0]
            for j in range(i + 1, len(document_ids)):
                candidates_b = by_document_period[document_ids[j]].get(period, [])
                if len(candidates_b) != 1:
                    continue
                value_b = candidates_b[0]

                difference = ComparisonDifference(
                    document_id_a=document_ids[i],
                    document_id_b=document_ids[j],
                    company_a=companies[i],
                    company_b=companies[j],
                    fiscal_period=period,
                )

                basis_a = (value_a.statement_basis or "").strip().lower()
                basis_b = (value_b.statement_basis or "").strip().lower()
                allowed_bases = {"consolidated", "standalone"}
                if basis_a not in allowed_bases or basis_b not in allowed_bases:
                    difference.warning = (
                        "Statement basis is missing or unverified; values were "
                        "not compared. Both reports must identify consolidated "
                        "or standalone basis."
                    )
                elif basis_a != basis_b:
                    difference.warning = (
                        f"Statement basis mismatch: {basis_a} vs {basis_b}; "
                        "values were not compared."
                    )
                elif value_a.value is None or value_b.value is None:
                    difference.warning = "One or both values are unavailable."
                elif not value_a.currency or not value_b.currency:
                    difference.warning = (
                        "Percentage and absolute differences were not calculated "
                        "because currency information is unavailable."
                    )
                elif value_a.currency != value_b.currency:
                    difference.warning = (
                        f"Currency mismatch: {value_a.currency} vs "
                        f"{value_b.currency}; unsupported currency conversion."
                    )
                elif value_a.normalized_value is None or value_b.normalized_value is None:
                    difference.warning = (
                        "Unit scale could not be normalized safely."
                    )
                else:
                    absolute = value_a.normalized_value - value_b.normalized_value
                    difference.absolute_difference = round(absolute, 10)
                    difference.comparison_unit = value_a.normalized_unit
                    if value_b.normalized_value == 0:
                        difference.warning = (
                            "Percentage difference not calculated because "
                            "the denominator is zero."
                        )
                    else:
                        difference.percentage_difference = round(
                            (absolute / value_b.normalized_value) * 100,
                            10,
                        )
                if difference.warning:
                    warnings.append(
                        f"{metric_name} comparison for {companies[i]} and "
                        f"{companies[j]} in {_period_key(period)}: "
                        f"{difference.warning}"
                    )

                differences.append(difference)

    if not all_periods:
        for index, document_id in enumerate(document_ids):
            values.append(
                ComparisonValue(
                    document_id=document_id,
                    company_name=companies[index],
                    fiscal_period=None,
                    value=None,
                    available=False,
                )
            )
        warnings.append(
            f"{metric_name} is unavailable in all selected documents."
        )

    return MetricComparison(
        metric_name=metric_name,
        values=values,
        warnings=warnings,
        differences=differences,
        unavailable=not any(value.available for value in values),
    )


def _compare_ratios(
    document_ids: list[str],
    companies: list[str],
    payloads: list[dict[str, Any]],
) -> list[MetricComparison]:
    comparisons: list[MetricComparison] = []

    for field_name, metric_name in RATIO_METRICS:
        values: list[ComparisonValue] = []
        warnings: list[str] = []
        available_any = False

        for index, document_id in enumerate(document_ids):
            ratios = payloads[index].get("ratios")
            ratio_value = ratios.get(field_name) if isinstance(ratios, dict) else None
            numeric_value = _safe_number(ratio_value)
            available_any = available_any or numeric_value is not None
            if numeric_value is None:
                warnings.append(
                    f"{metric_name} is unavailable for {companies[index]} ({document_id})."
                )
            values.append(
                ComparisonValue(
                    document_id=document_id,
                    company_name=companies[index],
                    fiscal_period=None,
                    value=numeric_value,
                    unit="ratio",
                    details={"source_field": f"ratios.{field_name}",
                             "period_specific": False},
                    available=numeric_value is not None,
                )
            )

        differences: list[ComparisonDifference] = []
        for i in range(len(values)):
            for j in range(i + 1, len(values)):
                left, right = values[i], values[j]
                if left.value is None or right.value is None:
                    continue
                delta = left.value - right.value
                difference = ComparisonDifference(
                    document_id_a=document_ids[i],
                    document_id_b=document_ids[j],
                    company_a=companies[i],
                    company_b=companies[j],
                    fiscal_period="Not period-specific",
                    absolute_difference=round(delta, 10),
                    comparison_unit="ratio",
                )
                if right.value != 0:
                    difference.percentage_difference = round(delta / right.value * 100, 10)
                else:
                    difference.warning = "Relative difference not calculated because Company B ratio is zero."
                differences.append(difference)

        if not available_any:
            warnings.append(f"{metric_name} is unavailable in all selected documents.")
        warnings.append(
            f"{metric_name} values are stored as document-level ratios without a fiscal period; "
            "differences are descriptive and are not period-matched."
        )

        comparisons.append(
            MetricComparison(
                metric_name=f"Financial Ratios - {metric_name}",
                values=values,
                warnings=warnings,
                differences=differences,
                unavailable=not available_any,
            )
        )

    return comparisons


def _compare_revenue_trends(
    document_ids: list[str],
    companies: list[str],
    payloads: list[dict[str, Any]],
) -> MetricComparison:
    values: list[ComparisonValue] = []
    warnings: list[str] = []
    available_any = False

    for index, document_id in enumerate(document_ids):
        trend = payloads[index].get("revenue_trend")
        if not isinstance(trend, dict):
            warnings.append(
                f"Revenue Trend is unavailable for "
                f"{companies[index]} ({document_id})."
            )
            values.append(
                ComparisonValue(
                    document_id=document_id,
                    company_name=companies[index],
                    fiscal_period=None,
                    value=None,
                    available=False,
                )
            )
            continue

        percentage_change = _safe_number(trend.get("percentage_change"))
        available_any = available_any or percentage_change is not None
        periods = trend.get("periods") or []
        raw_period = ", ".join(str(period) for period in periods) if periods else None
        values.append(
            ComparisonValue(
                document_id=document_id,
                company_name=companies[index],
                fiscal_period=raw_period,
                value=percentage_change,
                unit="percent",
                details=dict(trend),
                available=percentage_change is not None,
            )
        )

    if not available_any:
        warnings.append("Revenue Trend is unavailable in all selected documents.")

    return MetricComparison(
        metric_name="Revenue Trend",
        values=values,
        warnings=warnings,
        unavailable=not available_any,
    )


async def compare_documents(
    request: ComparisonRequest,
) -> ComparisonResult:
    """Retrieve saved results and produce a structured financial comparison."""

    document_ids = validate_request(request)
    companies, payloads, warnings = await _retrieve_prepared_inputs(document_ids)

    def _issuer_key(value: str) -> str:
        normalized = re.sub(r"[^a-z0-9]+", " ", (value or "").lower())
        normalized = re.sub(
            r"\b(private|limited|ltd|incorporated|inc|corporation|corp|plc|llc|llp)\b",
            " ", normalized,
        )
        return re.sub(r"\s+", " ", normalized).strip()

    issuer_keys = [_issuer_key(name) for name in companies]
    known_issuer_keys = [key for key in issuer_keys if key]
    if len(known_issuer_keys) != len(set(known_issuer_keys)):
        warnings.append(
            "Multiple selected reports resolve to the same reporting entity. "
            "Treat this as same-company period/history analysis, not as a "
            "peer-company benchmark; overlapping fiscal periods may represent "
            "duplicate disclosures."
        )

    comparisons = [
        _compare_core_metric(
            metric_name,
            field_name,
            document_ids,
            companies,
            payloads,
        )
        for field_name, metric_name in CORE_METRICS
    ]
    comparisons.extend(
        _compare_ratios(document_ids, companies, payloads)
    )
    comparisons.append(
        _compare_revenue_trends(document_ids, companies, payloads)
    )

    for payload in payloads:
        # The extraction already records unavailable metrics explicitly.
        if not isinstance(payload, dict):
            continue

    return ComparisonResult(
        document_ids=document_ids,
        companies=companies,
        comparisons=comparisons,
        warnings=warnings,
    )