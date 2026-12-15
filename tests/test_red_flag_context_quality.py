from types import SimpleNamespace

from backend.red_flag_agent.agent import analyze_pages


def _page(text, number=1):
    return SimpleNamespace(page_number=number, text=text)


def test_no_material_weakness_is_not_high_risk():
    findings = analyze_pages([_page(
        "Management has confirmed that there have been no material weaknesses "
        "in internal controls over financial reporting."
    )])
    assert not any(f["category"] == "audit_control" for f in findings)


def test_audit_procedure_phrase_is_not_material_weakness():
    findings = analyze_pages([_page(
        "The auditor is assessing the risk that a material weakness exists "
        "and testing and evaluating the design and operating effectiveness of controls."
    )])
    assert not any(f["category"] == "audit_control" for f in findings)


def test_explicit_material_weakness_is_flagged():
    findings = analyze_pages([_page(
        "The company identified a material weakness in its internal controls."
    )])
    assert any(f["category"] == "audit_control" and f["severity"] == "high" for f in findings)


def test_no_impairment_loss_is_not_a_red_flag():
    findings = analyze_pages([_page(
        "The carrying value of the asset had no impairment loss recognized for the year."
    )])
    assert not any("impairment" in f["title"].lower() for f in findings)


def test_reversed_impairment_is_not_reported_as_adverse_loss():
    findings = analyze_pages([_page(
        "An impairment loss is reversed in the Consolidated Statement of Profit and Loss."
    )])
    assert not any("impairment" in f["title"].lower() for f in findings)


def test_explicit_impairment_charge_remains_flagged():
    findings = analyze_pages([_page(
        "The group recognized a significant impairment charge of 450 million during FY2025."
    )])
    assert any("impairment" in f["title"].lower() for f in findings)


def test_split_material_weakness_sentence_keeps_full_evidence_context():
    findings = analyze_pages([_page(
        "The audit identified a material weakness\n"
        "in the Company's internal control over financial reporting."
    )])
    finding = next(f for f in findings if f["category"] == "audit_control")
    assert "internal control over financial reporting" in finding["evidence"]


def test_duplicate_rule_matches_on_same_page_are_merged():
    page = _page(
        "Qualified Opinion. We have audited the financial statements. "
        "Except for the effect of the matter described in the Basis for Qualified Opinion, "
        "the statements give a true and fair view. The auditor supports its qualified opinion."
    )
    findings = analyze_pages([page])
    qualified = [f for f in findings if f["title"] == "Qualified audit opinion"]
    assert len(qualified) == 1


def test_contents_page_debt_keywords_are_not_reported_as_rising_debt():
    page = _page(
        "Annual Report 2019-20 Contents Corporate overview 01 Statutory Reports 84 "
        "Management Discussion and Analysis 106 Directors Report 146 "
        "Corporate Governance 187 Financial Statements 198 Standalone Financials 267 "
        "Consolidated Financials 307 Rising debt and borrowings increased"
    )
    findings = analyze_pages([page])
    assert not any(f["category"] == "rising_debt" for f in findings)


def test_positive_liquidity_disclosure_is_filtered_but_real_stress_is_detected():
    from backend.red_flag_agent.agent import _is_non_adverse_mention

    positive = (
        "The Bank has a very limited exposure to liquidity risk. "
        "Its diversified liquid assets should provide adequate and timely liquidity."
    )
    adverse = "The Bank is facing a severe liquidity crisis and cannot meet short-term obligations."
    assert _is_non_adverse_mention("liquidity_risk", positive)
    assert not _is_non_adverse_mention("liquidity_risk", adverse)


def test_trend_finding_evidence_is_relevant_clause_not_page_prefix():
    page = _page(
        "Annual report contents and general overview. "
        "The company's total borrowings increased by 35% during FY2025 due to refinancing. "
        "Management expects stable revenue next year."
    )
    findings = analyze_pages([page])
    debt = next(f for f in findings if f["category"] == "rising_debt")
    assert "borrowings increased by 35%" in debt["evidence"].lower()
    assert "annual report contents" not in debt["evidence"].lower()


def test_qualified_opinion_severity_is_high_not_critical():
    from backend.red_flag_agent.agent import RULES
    rule = next(r for r in RULES if r["title"] == "Qualified audit opinion")
    assert rule["severity"] == "high"


def test_distinct_standalone_and_consolidated_qualified_opinions_keep_their_pages():
    pages = [
        _page("Qualified Opinion. Except for the effect of the matter described below, the standalone statements are fairly presented.", 238),
        _page("Qualified Opinion. Except for the effect of the matter described below, the consolidated statements are fairly presented.", 307),
    ]
    findings = analyze_pages(pages)
    qualified = [f for f in findings if f["title"] == "Qualified audit opinion"]
    assert {f["page_number"] for f in qualified} == {238, 307}


def test_conditional_liquidity_risk_is_not_presented_as_confirmed():
    from backend.red_flag_agent.agent import _is_non_adverse_mention
    text = "The company could face a liquidity crisis if refinancing is unavailable."
    assert _is_non_adverse_mention("liquidity_risk", text)


def test_material_uncertainty_related_to_going_concern_is_detected():
    page = _page(
        "MATERIAL UNCERTAINTY RELATED TO GOING CONCERN. "
        "The Bank incurred a loss for the year and these events indicate material uncertainty."
    , 308)
    findings = analyze_pages([page])
    assert any(f["category"] == "going_concern" and f["severity"] == "critical" for f in findings)
