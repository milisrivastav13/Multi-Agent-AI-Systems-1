"""Regression tests for extraction normalization and comparison scales."""

from types import SimpleNamespace

from backend.extraction_agent.agent import (
    _compatible_units,
    _compute_ratios,
    _convert_to_common_scale,
    _detect_unit,
    _extract_ebitda,
    _extract_statement_metrics,
    _prefer_multiline_balance_metrics,
    _extract_multiline_balance_sheet_metrics,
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
            {"revenue": [{"value": 100, "unit": "INR crores", "fiscal_period": "FY2025", "statement_basis": "consolidated"}]},
            {"revenue": [{"value": 10000, "unit": "INR lakhs", "fiscal_period": "FY2025", "statement_basis": "consolidated"}]},
        ],
    )
    assert same_currency.differences[0].absolute_difference == 0

    mixed_currency = _compare_core_metric(
        "Revenue", "revenue", ["a", "b"], ["Company A", "Company B"],
        [
            {"revenue": [{"value": 100, "unit": "INR crores", "fiscal_period": "FY2025", "statement_basis": "consolidated"}]},
            {"revenue": [{"value": 2, "unit": "USD billions", "fiscal_period": "FY2025", "statement_basis": "consolidated"}]},
        ],
    )
    assert mixed_currency.differences[0].absolute_difference is None
    assert "Currency mismatch" in mixed_currency.differences[0].warning


def test_total_expenses_preferred_over_operating_expense_subtotal():
    page = SimpleNamespace(
        page_number=10,
        text=(
            "Consolidated Statement of Profit and Loss\n"
            "(In INR crores)\n2025 2024\n"
            "Total operating expenses 15219 14510\n"
            "Total expenses 128982 122393\n"
        ),
    )
    result = _extract_statement_metrics([page], {10: "consolidated"})
    assert [m.value for m in result["expenses"]] == [128982.0, 122393.0]
    assert all("total expenses" in m.raw_text.lower() for m in result["expenses"])


def test_total_liabilities_and_equity_is_not_misclassified_as_liabilities():
    page = SimpleNamespace(
        page_number=11,
        text=(
            "Consolidated Balance Sheet\n(In INR crores)\n2025 2024\n"
            "Total liabilities and equity 148903 137814\n"
            "Total current liabilities 42850 38794\n"
        ),
    )
    result = _extract_statement_metrics([page], {11: "consolidated"})
    assert result["liabilities"] == []
    assert [m.value for m in result["current_liabilities"]] == [42850.0, 38794.0]


def test_period_detection_ignores_historical_years_in_unrelated_note_text():
    from backend.extraction_agent.agent import _get_table_periods

    text = (
        "Notes to financial statements\n"
        "Historical reference FY2012 and FY2016\n"
        "Other disclosure text\n"
        "Notes 2024-25 2023-24\n"
        "Total Equity 843200 793481\n"
    )
    assert _get_table_periods(text, 2, row_index=4) == ["FY2025", "FY2024"]


def test_d_and_a_is_rejected_from_note_page_without_primary_statement_heading():
    page = SimpleNamespace(
        page_number=12,
        text=(
            "Notes to the Financial Statements\n"
            "2025 2024\n"
            "Depreciation and amortization 31202 31202\n"
        ),
    )
    result = _extract_statement_metrics([page], {12: "consolidated"})
    assert result["depreciation_amortization"] == []


def test_profit_after_tax_preferred_over_profit_for_year():
    page = SimpleNamespace(
        page_number=15,
        text=(
            "Consolidated Statement of Profit and Loss\n"
            "(In INR crores)\n2025 2024\n"
            "Profit After Tax 80787 78633\n"
            "Share of Profit of Associates and Joint Ventures 522 387\n"
            "Profit for the year 81309 79020\n"
        ),
    )
    result = _extract_statement_metrics([page], {15: "consolidated"})
    assert [m.value for m in result["net_profit"]] == [80787.0, 78633.0]
    assert all("profit after tax" in m.raw_text.lower() for m in result["net_profit"])


def test_unit_falls_back_to_unambiguous_page_statement_unit():
    page = SimpleNamespace(
        page_number=16,
        text=(
            "Consolidated Balance Sheet\n"
            "Statement details\n2025 2024\n"
            + "\n".join(["Additional heading"] * 14)
            + "\nTotal current liabilities 42850 38794\n"
            "(Amounts in INR crores)\n"
        ),
    )
    result = _extract_statement_metrics([page], {16: "consolidated"})
    assert [m.unit for m in result["current_liabilities"]] == [
        "INR crores", "INR crores"
    ]



def test_generic_liabilities_label_is_not_accepted_as_total_liabilities():
    page = SimpleNamespace(
        page_number=30,
        text=(
            "Consolidated Balance Sheet\n"
            "(In INR crores)\n2024 2023\n"
            "Total assets 137814 125816\n"
            "Total equity 88461 75795\n"
            "Liabilities 2130 2058\n"
        ),
    )
    result = _extract_statement_metrics([page], {30: "consolidated"})
    assert result["liabilities"] == []
    result = _prefer_multiline_balance_metrics(
        result, _extract_multiline_balance_sheet_metrics([page], {30: "consolidated"})
    )
    assert [m.value for m in result["liabilities"]] == [49353.0, 50021.0]
    assert all("derived total liabilities" in m.raw_text.lower()
               for m in result["liabilities"])


def test_statement_heading_unit_is_inherited_on_balance_sheet_continuation():
    pages = [
        SimpleNamespace(
            page_number=40,
            text=(
                "Consolidated Balance Sheet\n"
                "(In INR crores)\n2024 2023\n"
                "Total assets 137814 125816\n"
            ),
        ),
        SimpleNamespace(
            page_number=41,
            text=(
                "Consolidated Balance Sheet (contd.)\n"
                "2024 2023\n"
                "Total current liabilities 38794 39186\n"
                "Total equity 88461 75795\n"
            ),
        ),
    ]
    result = _extract_statement_metrics(
        pages, {40: "consolidated", 41: "consolidated"}
    )
    assert [m.unit for m in result["current_liabilities"]] == [
        "INR crores", "INR crores"
    ]
    assert [m.unit for m in result["shareholders_equity"]] == [
        "INR crores", "INR crores"
    ]


def test_narrative_depreciation_is_not_promoted_to_financial_metric():
    from backend.extraction_agent.agent import _extract_narrative_depreciation

    page = SimpleNamespace(
        page_number=205,
        text=(
            "Depreciation and amortization expense in the Statement of Profit "
            "and Loss. (In INR crore) Particulars Cost Accumulated depreciation "
            "Net book value 31202 31202. For 2024 and 2023."
        ),
    )
    assert _extract_narrative_depreciation([page], {205: "consolidated"}) == []



def test_consolidated_liabilities_not_derived_from_parent_only_equity():
    assets = [
        FinancialMetric(
            value=1000, unit="INR crores", fiscal_period="FY2025",
            page_number=1, raw_text="Total assets 1000",
            statement_basis="consolidated",
        )
    ]
    parent_equity = [
        FinancialMetric(
            value=700, unit="INR crores", fiscal_period="FY2025",
            page_number=1, raw_text="Equity attributable to owners 700",
            statement_basis="consolidated",
        )
    ]
    extracted = {
        "total_assets": assets,
        "shareholders_equity": parent_equity,
        "liabilities": [],
    }
    result = _prefer_multiline_balance_metrics(extracted, {})
    assert result["liabilities"] == []


def test_comparison_blocks_consolidated_vs_standalone_even_when_period_and_currency_match():
    result = _compare_core_metric(
        "Revenue", "revenue", ["a", "b"], ["Company A", "Company B"],
        [
            {"revenue": [{"value": 100, "unit": "INR crores", "fiscal_period": "FY2025", "statement_basis": "consolidated"}]},
            {"revenue": [{"value": 80, "unit": "INR crores", "fiscal_period": "FY2025", "statement_basis": "standalone"}]},
        ],
    )
    difference = result.differences[0]
    assert difference.absolute_difference is None
    assert "basis mismatch" in difference.warning.lower()


def test_comparison_blocks_unverified_statement_basis():
    result = _compare_core_metric(
        "Revenue", "revenue", ["a", "b"], ["Company A", "Company B"],
        [
            {"revenue": [{"value": 100, "unit": "INR crores", "fiscal_period": "FY2025"}]},
            {"revenue": [{"value": 80, "unit": "INR crores", "fiscal_period": "FY2025", "statement_basis": "consolidated"}]},
        ],
    )
    difference = result.differences[0]
    assert difference.absolute_difference is None
    assert "unverified" in difference.warning.lower()


def test_comparison_preserves_source_citation_and_page_number():
    result = _compare_core_metric(
        "Revenue", "revenue", ["a", "b"], ["Company A", "Company B"],
        [
            {"revenue": [{"value": 100, "unit": "INR crores", "fiscal_period": "FY2025", "statement_basis": "consolidated", "citation": {"page_number": 12, "text": "Revenue from operations 100"}}]},
            {"revenue": [{"value": 90, "unit": "INR crores", "fiscal_period": "FY2025", "statement_basis": "consolidated", "citation": {"page_number": 19, "text": "Revenue from operations 90"}}]},
        ],
    )
    first = next(value for value in result.values if value.document_id == "a")
    assert first.page_number == 12
    assert first.citation["text"] == "Revenue from operations 100"
    assert result.differences[0].absolute_difference == 100_000_000.0
