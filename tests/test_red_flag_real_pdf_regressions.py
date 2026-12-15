from types import SimpleNamespace

from backend.red_flag_agent.agent import analyze_pages_detailed, _is_contents_or_index_page


def page(text, number):
    return SimpleNamespace(text=text, page_number=number)


def test_contents_tail_does_not_hide_auditor_qualification_and_going_concern():
    text = (
        "Annual Report 2019-20 Contents Corporate overview 01 Statutory Reports 84 "
        "Financial statements 198 Standalone Financials 267 Consolidated Financials "
        "Independent Auditor's Report Qualified Opinion We have audited the Bank. "
        "Material uncertainty related to going concern. We draw attention to Note 18.3."
    )
    detected, _ = analyze_pages_detailed([page(text, 238)])
    titles = {item['title'] for item in detected}
    assert "Qualified audit opinion" in titles
    assert "Going concern warning" in titles


def test_explicit_rbi_capital_ratio_breach_is_detected():
    text = (
        "The Bank has breached the regulatory requirements of the Reserve Bank of India "
        "regarding maintaining the minimum Common Equity Tier 1 and Tier 1 capital ratios. "
        "The CET1 ratio and Tier 1 capital ratios stood below the minimum requirements."
    )
    detected, _ = analyze_pages_detailed([page(text, 238)])
    assert any(item['category'] == 'regulatory_breach' for item in detected)


def test_genuine_contents_page_still_filtered_out():
    text = (
        "Annual Report Contents Corporate overview 01 Statutory Reports 84 "
        "Financial statements 198 Management discussion and analysis 106 "
        "Directors report 146 Corporate governance 187 Standalone Financials 267"
    )
    assert _is_contents_or_index_page(text)
