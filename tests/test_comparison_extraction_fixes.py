"""Regression tests for extraction normalization and comparison scales."""

from types import SimpleNamespace

from backend.extraction_agent.agent import (
    _compatible_units,
    _compute_ratios,
    _convert_to_common_scale,
    _detect_unit,
    _extract_ebitda,
    _extract_statement_metrics,
)
from backend.extraction_agent.models import FinancialMetric, FinancialMetricSchema
from backend.comparison_agent.agent import _compare_core_metric, _parse_unit


def test_unit_detection_uses_local_currency_and_scale():
    assert _detect_unit("USD 13.0 billion") == "USD billions"
    assert _detect_unit("₹ 2,394 crore") == "INR crores"
    assert _detect_unit("Rs. 25 lakh") == "INR lakhs"
    assert _detect_unit("USD millions and INR crore") == "Unknown"


def test_indian_scales_normalize_to_same_currency_millions():
    assert _convert_to_common_scale(2, "INR crores") == (20.0, "INR millions")
    assert _convert_to_common_scale(100, "INR lakhs") == (10.0, "INR millions")
    assert _compatible_units("INR crores", "INR lakhs")
    assert not _compatible_units("INR crores", "USD crores")


def test_comparison_agent_parses_crore_and_lakh():
    assert _parse_unit("INR crores") == ("INR", "crore", 10_000_000.0)
    assert _parse_unit("INR lakhs") == ("INR", "lakh", 100_000.0)


def test_ebitda_proxy_has_both_source_components_and_correct_scale():
    operating_income = FinancialMetric(
        value=23882, unit="USD millions", fiscal_period="FY2025",
        page_number=80, raw_text="Operating income 23882",
    )
    depreciation = FinancialMetric(
        value=13, unit="USD billions", fiscal_period="FY2025",
        page_number=61, raw_text="Depreciation and amortization 13",
    )
    result = _extract_ebitda([operating_income], [depreciation])
    assert len(result) == 1
    assert result[0].value == 36882
    assert result[0].unit == "USD millions"
    assert "not reported ebitda" in result[0].citation["text"].lower()
    assert len(result[0].citation["components"]) == 2


def test_profit_margin_normalizes_different_scales_of_same_currency():
    revenue = [FinancialMetric(value=100, unit="INR crores", fiscal_period="FY2025")]
    profit = [FinancialMetric(value=10, unit="INR lakhs", fiscal_period="FY2025")]
    ratios = _compute_ratios(revenue, profit, [], [], [], [])
    assert ratios.profit_margin == 0.001


def test_liabilities_narrative_false_positive_is_excluded():
    page = SimpleNamespace(
        page_number=1,
        text=(
            "Annual report in INR crores 2025 2024\n"
            "Consolidated statements\n"
            "Total liabilities 500 450\n"
            "Liabilities equal to the estimated fair value of obligations 31202\n"
        ),
    )
    result = _extract_statement_metrics([page], {1: "consolidated"})
    assert [item.value for item in result["liabilities"]] == [500.0, 450.0]


def test_ebitda_citation_components_fit_extraction_schema():
    metric = FinancialMetric(
        value=36882,
        unit="USD millions",
        fiscal_period="FY2025",
        page_number=80,
        raw_text="EBITDA proxy",
        citation={
            "page_number": 80,
            "text": "EBITDA proxy from two source metrics.",
            "components": [
                {"metric": "operating_income", "page_number": 80, "value": 23882},
                {"metric": "depreciation_amortization", "page_number": 61, "value": 13},
            ],
        },
    )
    schema = FinancialMetricSchema.model_validate({
        "value": metric.value, "unit": metric.unit,
        "fiscal_period": metric.fiscal_period, "page_number": metric.page_number,
        "raw_text": metric.raw_text, "citation": metric.citation,
    })
    assert len(schema.citation.components) == 2


def test_comparison_normalizes_crore_and_lakh_but_never_crosses_currency():
    same_currency = _compare_core_metric(
        "Revenue", "revenue", ["a", "b"], ["Company A", "Company B"],
        [
            {"revenue": [{"value": 100, "unit": "INR crores", "fiscal_period": "FY2025"}]},
            {"revenue": [{"value": 10000, "unit": "INR lakhs", "fiscal_period": "FY2025"}]},
        ],
    )
    assert same_currency.differences[0].absolute_difference == 0

    mixed_currency = _compare_core_metric(
        "Revenue", "revenue", ["a", "b"], ["Company A", "Company B"],
        [
            {"revenue": [{"value": 100, "unit": "INR crores", "fiscal_period": "FY2025"}]},
            {"revenue": [{"value": 2, "unit": "USD billions", "fiscal_period": "FY2025"}]},
        ],
    )
    assert mixed_currency.differences[0].absolute_difference is None
    assert "Currency mismatch" in mixed_currency.differences[0].warning
