"""Regression coverage for company-agnostic financial statement extraction."""

from types import SimpleNamespace

from backend.extraction_agent.agent import (
    _analyse_revenue_trend,
    _build_page_sections,
    _clean_row_values,
    _extract_company_name,
    _extract_statement_metrics,
)
from backend.extraction_agent.models import FinancialMetric


def page(number, text):
    return SimpleNamespace(page_number=number, text=text)


def test_indian_comma_grouping_preserves_full_amount():
    assert _clean_row_values("Revenue from operations 1,78,650 1,62,990") == [
        178650.0, 162990.0
    ]


def test_standalone_and_consolidated_metrics_are_both_retained():
    pages = [
        page(1, "Consolidated Statement of Profit and Loss\n(USD millions)\n2025 2024\nRevenue 500 450\nNet income 100 90"),
        page(2, "Standalone Statement of Profit and Loss\n(In INR crores)\n2025 2024\nRevenue 300 250\nProfit for the year 60 50"),
    ]
    sections = _build_page_sections(pages)
    extracted = _extract_statement_metrics(pages, sections)

    assert {(m.fiscal_period, m.value, m.statement_basis) for m in extracted["revenue"]} == {
        ("FY2025", 500.0, "consolidated"),
        ("FY2024", 450.0, "consolidated"),
        ("FY2025", 300.0, "standalone"),
        ("FY2024", 250.0, "standalone"),
    }
    assert {(m.fiscal_period, m.value, m.statement_basis) for m in extracted["net_profit"]} == {
        ("FY2025", 100.0, "consolidated"),
        ("FY2024", 90.0, "consolidated"),
        ("FY2025", 60.0, "standalone"),
        ("FY2024", 50.0, "standalone"),
    }


def test_small_valid_financial_values_are_not_discarded():
    pages = [page(1, "Consolidated Statement of Profit and Loss\nUSD millions\n2025 2024\nRevenue 75.5 60.0")]
    extracted = _extract_statement_metrics(pages, {1: "consolidated"})
    assert [m.value for m in extracted["revenue"]] == [75.5, 60.0]


def test_company_name_prefers_issuer_over_stock_exchange_header():
    pages = [
        page(1, "TO ALL STOCK EXCHANGES\nBSE LIMITED\nNATIONAL STOCK EXCHANGE OF INDIA LIMITED\nFor Infosys Limited\nAnnual Report"),
    ]
    assert _extract_company_name(pages) == "Infosys Limited"


def test_revenue_trend_uses_consolidated_basis_and_normalizes_values():
    metrics = [
        FinancialMetric(value=500, unit="USD millions", fiscal_period="FY2025",
                        statement_basis="consolidated"),
        FinancialMetric(value=450, unit="USD millions", fiscal_period="FY2024",
                        statement_basis="consolidated"),
        FinancialMetric(value=300, unit="INR crores", fiscal_period="FY2025",
                        statement_basis="standalone"),
    ]
    trend = _analyse_revenue_trend(metrics)
    assert trend is not None
    assert trend.periods == ["FY2024", "FY2025"]
    assert trend.values == [450.0, 500.0]


def test_revenue_trend_rejects_mixed_currency():
    metrics = [
        FinancialMetric(value=500, unit="USD millions", fiscal_period="FY2025"),
        FinancialMetric(value=450, unit="INR crores", fiscal_period="FY2024"),
    ]
    assert _analyse_revenue_trend(metrics) is None


def test_revenue_code_reference_is_not_extracted_as_revenue():
    page = SimpleNamespace(
        page_number=188,
        text="Revenue Code of 1997 provides the legal framework for this disclosure.",
    )
    extracted = _extract_statement_metrics([page], {})
    assert not extracted.get("revenue")


def test_publisher_style_compound_inc_is_not_company_name():
    page = SimpleNamespace(
        page_number=1,
        text="DiversityInc recognition was mentioned in the report. Infosys Limited",
    )
    assert _extract_company_name([page]) == "Infosys Limited"


def test_company_identity_remains_unknown_without_issuer_context():
    pages = [page(1, "DiversityInc Limited was mentioned in a market award discussion.")]
    assert _extract_company_name(pages) is None



def test_publisher_byline_is_not_selected_as_reporting_company():
    pages = [page(1, "Published by Acme Inc.\nAnnual Report of Global Widgets Limited\nFinancial Statements")]
    assert _extract_company_name(pages) == "Global Widgets Limited"


def test_publisher_only_document_does_not_guess_reporting_company():
    pages = [page(1, "Published by Acme Inc.\nA recognition programme for leading employers")]
    assert _extract_company_name(pages) is None


def test_infosys_fy2023_revenue_keeps_basis_unit_period_and_page():
    pages = [
        page(10, "Consolidated Statement of Profit and Loss\n(INR crores)\nParticulars 2023 2022\nRevenue from operations 146767 121641"),
        page(20, "Standalone Statement of Profit and Loss\n(INR crores)\nParticulars 2023 2022\nRevenue from operations 124014 102000"),
    ]
    extracted = _extract_statement_metrics(
        pages, {10: "consolidated", 20: "standalone"}
    )
    revenue = extracted["revenue"]
    fy2023 = {
        (item.value, item.unit, item.fiscal_period, item.statement_basis, item.page_number)
        for item in revenue if item.fiscal_period == "FY2023"
    }
    assert fy2023 == {
        (146767.0, "INR crores", "FY2023", "consolidated", 10),
        (124014.0, "INR crores", "FY2023", "standalone", 20),
    }


def test_repeated_annual_report_title_beats_customer_case_study_mentions():
    pages = [
        page(
            1,
            "Infosys Integrated Annual Report 2023-24\n"
            "Infosys Integrated Annual Report 2023-24\n"
            "Microsoft Corporation is a technology company.\n"
            "Microsoft Corporation partnered with Infosys.\n"
            "Infosys Limited"
        ),
        page(
            2,
            "Infosys Integrated Annual Report 2023-24\n"
            "Infosys Integrated Annual Report 2023-24\n"
            "Infosys Limited"
        ),
    ]

    assert _extract_company_name(pages) == "Infosys Limited"
