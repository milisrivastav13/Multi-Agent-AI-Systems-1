"""Regression tests for statement-level selection across different issuers."""

from types import SimpleNamespace

from backend.extraction_agent.agent import (
    _build_page_sections,
    _extract_company_name,
    _extract_statement_metrics,
    _infer_document_currency,
    _detect_unit,
)
from backend.extraction_agent.models import FinancialMetric


def page(number, text):
    return SimpleNamespace(page_number=number, text=text)


def test_walmart_style_income_statement_prefers_total_revenue_and_group_profit():
    text = (
        "Consolidated Statements of Income\n"
        "(Dollar amounts in millions)\n"
        "2025 2024 2023\n"
        "Net sales 674538 642637 605881\n"
        "Total revenues 680985 648125 611289\n"
        "Operating expenses 139884 130971 127140\n"
        "Operating income 29348 27012 20428\n"
        "Consolidated net income 20157 16270 11292\n"
        "Consolidated net income attributable to Walmart 19436 15511 11680\n"
    )
    pages = [page(41, text)]
    extracted = _extract_statement_metrics(pages, {41: "consolidated"})

    assert [m.value for m in extracted["revenue"]] == [680985, 648125, 611289]
    assert [m.value for m in extracted["expenses"]] == [139884, 130971, 127140]
    assert [m.value for m in extracted["operating_income"]] == [29348, 27012, 20428]
    assert [m.value for m in extracted["net_profit"]] == [20157, 16270, 11292]
    assert all(m.unit == "USD millions" for m in extracted["revenue"])


def test_segment_schedule_does_not_override_consolidated_statement_rows():
    text = (
        "Segment Information\n"
        "2025 2024\n"
        "Operating income 23882 22154\n"
        "Total assets 16862 15682\n"
        "Consolidated operating income 29348 27012\n"
    )
    extracted = _extract_statement_metrics(
        [page(80, text)], {80: "consolidated"}
    )
    assert [m.value for m in extracted["operating_income"]] == [29348, 27012]
    assert extracted["total_assets"] == []


def test_disaggregated_revenue_total_row_is_recognized():
    text = (
        "Disaggregated revenue information\n"
        "(In INR crores)\n"
        "2026 2025\n"
        "North America 100167 94397\n"
        "Europe 57454 48595\n"
        "India 5102 5014\n"
        "Rest of World 15927 14984\n"
        "Total 178650 162990\n"
    )
    extracted = _extract_statement_metrics(
        [page(335, text)], {335: "consolidated"}
    )
    assert [m.value for m in extracted["revenue"]] == [178650, 162990]
    assert all(m.unit == "INR crores" for m in extracted["revenue"])


def test_company_currency_is_inferred_only_when_document_is_unambiguous():
    pages = [
        page(1, "Annual report. All amounts are stated in U.S. dollars."),
        page(2, "Consolidated Balance Sheet\nAmounts in millions\n2025 2024\nTotal assets 260823 252399"),
    ]
    assert _infer_document_currency(pages) == "USD"
    extracted = _extract_statement_metrics(pages, {1: "consolidated", 2: "consolidated"})
    assert [m.unit for m in extracted["total_assets"]] == ["USD millions", "USD millions"]


def test_company_name_ignores_exchange_addressees_and_executive_title():
    infosys = [
        page(
            1,
            "TO ALL STOCK EXCHANGES\n"
            "BSE LIMITED\n"
            "NATIONAL STOCK EXCHANGE OF INDIA LIMITED\n"
            "For Infosys Limited\nAnnual Report",
        )
    ]
    walmart = [
        page(1, "Doug McMillon President and Chief Executive Officer Walmart Inc")
    ]
    assert _extract_company_name(infosys) == "Infosys Limited"
    assert _extract_company_name(walmart) == "Walmart Inc"



def test_balance_sheet_prefers_total_group_equity_not_parent_equity_subtotal():
    text = (
        "Consolidated Balance Sheets\n"
        "(USD amounts in millions)\n"
        "2025 2024\n"
        "Total current assets 79458 76877\n"
        "Total assets 260823 252399\n"
        "Total current liabilities 96584 92415\n"
        "Total liabilities 163402 162050\n"
        "Total Walmart shareholders' equity 91013 83861\n"
        "Total shareholders' equity 97421 90349\n"
    )
    extracted = _extract_statement_metrics(
        [page(57, text)], {57: "consolidated"}
    )
    assert [m.value for m in extracted["total_assets"]] == [260823, 252399]
    assert [m.value for m in extracted["current_assets"]] == [79458, 76877]
    assert [m.value for m in extracted["current_liabilities"]] == [96584, 92415]
    assert [m.value for m in extracted["liabilities"]] == [163402, 162050]
    assert [m.value for m in extracted["shareholders_equity"]] == [97421, 90349]


def test_currency_detection_supports_common_global_reporting_currencies():
    assert _detect_unit("USD 13.0 billion") == "USD billions"
    assert _detect_unit("₹ 2,394 crore") == "INR crores"
    assert _detect_unit("Rs. 25 lakh") == "INR lakhs"
    assert _detect_unit("EUR 2.5 million") == "EUR millions"
    assert _detect_unit("CAD 700 million") == "CAD millions"
    assert _detect_unit("USD millions and INR crore") == "Unknown"
    assert _detect_unit("Amounts in millions") == "Unknown"


def test_document_currency_is_not_guessed_when_multiple_currencies_are_present():
    pages = [
        page(1, "Financial highlights: INR 500 crores"),
        page(2, "Foreign exchange disclosure: USD 20 million"),
    ]
    assert _infer_document_currency(pages) is None



def test_infosys_style_report_keeps_standalone_and_consolidated_data_separate():
    pages = [
        page(
            1,
            "TO ALL STOCK EXCHANGES\nBSE LIMITED\n"
            "NATIONAL STOCK EXCHANGE OF INDIA LIMITED\n"
            "For Infosys Limited\nRevised Integrated Annual Report",
        ),
        page(
            208,
            "Standalone Balance Sheet\n(In INR crores)\n2026 2025\n"
            "Total assets 126691 124936",
        ),
        page(
            210,
            "Standalone Statement of Profit and Loss\n(In INR crores)\n2026 2025\n"
            "Revenue from operations 148819 136592\n"
            "Total expenses 115407 105933\n"
            "Profit for the year 29211 25568",
        ),
        page(
            286,
            "Consolidated Balance Sheet\n(In INR crores)\n2026 2025\n"
            "Total assets 155967 148903",
        ),
        page(
            287,
            "Consolidated Balance Sheet (contd.)\n(In INR crores)\n2026 2025\n"
            "Total equity 93297 96203\n"
            "Total current liabilities 52322 42850\n"
            "Total equity and liabilities 155967 148903",
        ),
        page(
            295,
            "Consolidated Cash Flow Statement\n(In INR crores)\n2026 2025\n"
            "Profit for the year 29474 26750\n"
            "Depreciation and amortization 4902 4812",
        ),
        page(
            335,
            "Disaggregated revenue information\n(In INR crores)\n2026 2025\n"
            "North America 100167 94397\nEurope 57454 48595\n"
            "India 5102 5014\nRest of World 15927 14984\n"
            "Total 178650 162990",
        ),
    ]
    sections = _build_page_sections(pages)
    extracted = _extract_statement_metrics(pages, sections)

    assert sections[210] == "standalone"
    assert sections[287] == "consolidated"
    assert [(m.value, m.statement_basis) for m in extracted["revenue"]] == [
        (178650.0, "consolidated"),
        (162990.0, "consolidated"),
        (148819.0, "standalone"),
        (136592.0, "standalone"),
    ]
    assert [(m.value, m.statement_basis) for m in extracted["net_profit"][:2]] == [
        (29474.0, "consolidated"),
        (26750.0, "consolidated"),
    ]
    assert [m.value for m in extracted["depreciation_amortization"]] == [4902, 4812]
    assert [m.value for m in extracted["shareholders_equity"]] == [93297, 96203]
    assert [m.value for m in extracted["current_liabilities"]] == [52322, 42850]
    assert _extract_company_name(pages) == "Infosys Limited"



def test_profit_before_tax_is_never_misclassified_as_net_profit():
    text = (
        "Standalone Statement of Profit and Loss\n"
        "(In INR crores)\n"
        "2025 2024\n"
        "Net Profit Before Tax as per Statement of Profit and Loss 46128 55273\n"
        "Profit after tax 35262 39294\n"
    )
    extracted = _extract_statement_metrics(
        [page(60, text)], {60: "standalone"}
    )
    assert [m.value for m in extracted["net_profit"]] == [35262, 39294]
    assert all("before tax" not in (m.raw_text or "").lower()
               for m in extracted["net_profit"])


def test_segment_revenue_and_business_growth_commentary_are_not_company_revenue():
    text = (
        "Segment Information\n"
        "2025 2024\n"
        "Digital Services Revenue 25000 22000\n"
        "Revenue and EBITDA growth for the Digital Services business in FY 2024-25 were strong\n"
    )
    extracted = _extract_statement_metrics(
        [page(8, text)], {8: "consolidated"}
    )
    assert extracted["revenue"] == []


def test_historical_borrowings_note_is_not_total_debt():
    text = (
        "Notes to the Financial Statements\n"
        "borrowings taken prior to 1st April, 2016 which are subject to the earlier terms\n"
        "2016\n"
    )
    extracted = _extract_statement_metrics(
        [page(104, text)], {104: "consolidated"}
    )
    assert extracted["total_debt"] == []
