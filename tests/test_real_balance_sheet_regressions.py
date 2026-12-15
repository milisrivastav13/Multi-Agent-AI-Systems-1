from dataclasses import dataclass

from backend.extraction_agent.agent import (
    _build_page_sections,
    _extract_multiline_balance_sheet_metrics,
    _prefer_multiline_balance_metrics,
)


@dataclass
class FakePage:
    text: str
    page_number: int


def _metrics_for(text, page_number):
    pages = [FakePage(text, page_number)]
    sections = _build_page_sections(pages)
    multiline = _extract_multiline_balance_sheet_metrics(pages, sections)
    extracted = {name: [] for name in (
        "total_assets", "current_assets", "current_liabilities",
        "shareholders_equity", "liabilities"
    )}
    return _prefer_multiline_balance_metrics(extracted, multiline)


def _by_period(metrics, period):
    return next(m for m in metrics if m.fiscal_period == period)


def test_infosys_consolidated_balance_sheet_multiline_rows():
    page_286 = """Infosys Integrated Annual Report 2025-26
(In ₹ crore)
Particulars
As at March 31,
2026
2025
Assets
Current assets
Total current assets
1,03,489
97,099
Total assets
1,55,967
1,48,903
Consolidated Balance Sheet"""
    page_287 = """Infosys Integrated Annual Report 2025-26
Particulars
As at March 31,
2026
2025
Equity and liabilities
Equity
Total equity
93,297
96,203
Liabilities
Current liabilities
Total current liabilities
52,322
42,850
Consolidated Balance Sheet (contd.)"""

    pages = [FakePage(page_286, 286), FakePage(page_287, 287)]
    sections = {286: "consolidated", 287: "consolidated"}
    multiline = _extract_multiline_balance_sheet_metrics(pages, sections)
    extracted = {name: [] for name in (
        "total_assets", "current_assets", "current_liabilities",
        "shareholders_equity", "liabilities"
    )}
    result = _prefer_multiline_balance_metrics(extracted, multiline)

    assert _by_period(result["total_assets"], "FY2026").value == 155967
    assert _by_period(result["total_assets"], "FY2025").value == 148903
    assert _by_period(result["current_assets"], "FY2026").value == 103489
    assert _by_period(result["shareholders_equity"], "FY2026").value == 93297
    assert _by_period(result["current_liabilities"], "FY2026").value == 52322
    assert _by_period(result["liabilities"], "FY2026").value == 62670
    assert _by_period(result["total_assets"], "FY2026").unit == "INR crores"
    assert _by_period(result["total_assets"], "FY2026").page_number == 286


def test_walmart_consolidated_balance_sheet_multiline_rows():
    page_57 = """Walmart Inc.
Consolidated Balance Sheets
As of January 31,
(Amounts in millions)
2025
2024
ASSETS
Current assets:
Total current assets
79,458
76,877
Total assets
$
260,823
$
252,399
LIABILITIES, REDEEMABLE NONCONTROLLING INTEREST, AND SHAREHOLDERS' EQUITY
Current liabilities:
Total current liabilities
96,584
92,415
Redeemable noncontrolling interest
271
222
Shareholders' equity:
Total Walmart shareholders' equity
91,013
83,861
Nonredeemable noncontrolling interest
6,408
6,488
Total shareholders' equity
97,421
90,349
"""
    result = _metrics_for(page_57, 57)

    assert _by_period(result["total_assets"], "FY2025").value == 260823
    assert _by_period(result["current_assets"], "FY2025").value == 79458
    assert _by_period(result["current_liabilities"], "FY2025").value == 96584
    assert _by_period(result["shareholders_equity"], "FY2025").value == 97421
    assert _by_period(result["liabilities"], "FY2025").value == 163131
    assert _by_period(result["total_assets"], "FY2025").unit == "USD millions"
    assert _by_period(result["total_assets"], "FY2025").page_number == 57
