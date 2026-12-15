from types import SimpleNamespace

import pytest

from backend.red_flag_agent.agent import (
    RULES,
    TREND_RULES,
    _is_non_adverse_mention,
    _trend_is_supported,
    analyze_pages,
    analyze_pages_detailed,
)


@pytest.mark.parametrize(
    "text",
    [
        "There is no significant deficiency or material weakness in the Company's internal control.",
        "The auditor is assessing the risk that a material weakness exists and testing controls.",
        "The report confirms there have been no material weaknesses in internal controls.",
    ],
)
def test_non_adverse_material_weakness_mentions_are_filtered(text):
    assert _is_non_adverse_mention("audit_control", text)


def test_actual_material_weakness_is_not_filtered():
    assert not _is_non_adverse_mention(
        "audit_control",
        "The company identified a material weakness in internal control.",
    )


@pytest.mark.parametrize(
    "text",
    [
        "Goodwill could give rise to significant impairment charges in the future.",
        "Any impairment loss that is required to be recorded is recognized as an impairment loss or gain in Statement of Profit and Loss.",
        "The Company recognizes any impairment loss on the assets associated with that contract.",
        "Impairment loss recognized / (reversed) under expected credit loss model.",
        "The asset had no impairment loss been recognized for the year.",
        "An impairment loss is reversed in the Consolidated Statement of Profit and Loss.",
    ],
)
def test_non_adverse_impairment_mentions_are_filtered(text):
    assert _is_non_adverse_mention("financial_anomaly", text)


@pytest.mark.parametrize(
    "text",
    [
        "The company recognized an impairment loss during the year.",
        "An impairment loss of INR 50 crore was recognized during the year.",
        "The company recorded a significant impairment charge in the current year.",
    ],
)
def test_actual_impairment_booking_is_not_filtered(text):
    assert not _is_non_adverse_mention("financial_anomaly", text)


def test_split_negative_and_table_qualifiers_are_kept_in_context():
    pages = [
        SimpleNamespace(
            page_number=99,
            text=(
                "There is no significant deficiency or\n"
                "material weakness in the Company's internal control over "
                "financial reporting."
            ),
        ),
        SimpleNamespace(
            page_number=226,
            text=(
                "Balance at the beginning 673 615\n"
                "Impairment loss recognized /\n"
                "(reversed) under expected credit loss model"
            ),
        ),
    ]

    assert analyze_pages(pages) == []


def test_actual_impairment_and_rising_debt_are_detected():
    pages = [
        SimpleNamespace(
            page_number=205,
            text="The company recognized an impairment loss during the year.",
        ),
        SimpleNamespace(
            page_number=10,
            text="The company's total borrowings increased significantly during the year.",
        ),
    ]

    findings = analyze_pages(pages)
    categories = {item["category"] for item in findings}

    assert "financial_anomaly" in categories
    assert "rising_debt" in categories
    assert len(findings) == 2


def test_rising_debt_requires_direct_metric_change():
    rule = next(item for item in TREND_RULES if item["category"] == "rising_debt")

    assert not _trend_is_supported(rule, "The company is debt-free.")
    assert _trend_is_supported(rule, "The company's total borrowings increased.")


@pytest.mark.parametrize(
    "text",
    [
        "The allowance for lifetime expected credit loss on customer balances was 139 crore.",
        "Impairment loss recognized / (reversed), net under expected credit loss model.",
        "Impairment loss recognized / (reversed) under expected credit loss model.",
    ],
)
def test_expected_credit_loss_allowance_is_not_asset_impairment_flag(text):
    assert _is_non_adverse_mention("financial_anomaly", text)


def test_page_wide_negative_assurance_is_not_flagged_when_lines_are_split():
    page = SimpleNamespace(
        page_number=99,
        text=(
            "Relying on its review and discussions with Management, the Committee "
            "believes that the financial statements are fairly presented and that "
            "there is no significant deficiency or material weakness in the "
            "Company's internal control over financial reporting."
        ),
    )
    assert analyze_pages([page]) == []


def test_detailed_analysis_preserves_filtered_reason_and_source_metadata():
    pages = [SimpleNamespace(page_number=99, text=(
        "There is no significant deficiency or material weakness in the Company's "
        "internal control over financial reporting."
    ))]
    findings, filtered = analyze_pages_detailed(pages)
    assert findings == []
    assert len(filtered) == 1
    item = filtered[0]
    assert item["status"] == "filtered"
    assert item["original_category"] == "audit_control"
    assert item["original_severity"] == "high"
    assert item["page_number"] == 99
    assert "Negative assurance" in item["filter_reason"]
    assert "material weakness" in item["evidence"].lower()


@pytest.mark.parametrize(
    "text,category",
    [
        ("The company faces a severe liquidity shortfall.", "liquidity_risk"),
        ("Net cash used in operating activities was substantial this year.", "cash_flow_risk"),
        ("The company is experiencing difficulty servicing its debt.", "debt_risk"),
        ("The company incurred a net loss for the year.", "profitability_risk"),
    ],
)
def test_explicit_financial_stress_patterns_are_detected(text, category):
    findings = analyze_pages([SimpleNamespace(page_number=12, text=text)])
    assert any(item["category"] == category for item in findings)


@pytest.mark.parametrize(
    "text,category",
    [
        ("The company reported no liquidity stress.", "liquidity_risk"),
        ("Operating cash flow was not negative.", "cash_flow_risk"),
        ("The company did not default on its debt.", "debt_risk"),
    ],
)
def test_negated_financial_stress_mentions_are_not_flagged(text, category):
    assert _is_non_adverse_mention(category, text)


@pytest.mark.asyncio
async def test_agent_persists_detected_and_filtered_records_separately(monkeypatch):
    import backend.red_flag_agent.agent as agent_module

    saved = []

    async def fake_save(**kwargs):
        saved.append(kwargs)
        return True

    monkeypatch.setattr(agent_module, "extract_text", lambda _path: [
        SimpleNamespace(page_number=7, text="The company identified a material weakness in internal controls."),
        SimpleNamespace(page_number=8, text="There is no material weakness in internal controls."),
    ])
    monkeypatch.setattr(agent_module, "save_red_flag_analysis", fake_save)

    result = await agent_module.run_red_flag_agent(
        file_path="unused.pdf",
        document_id="doc-test",
        filename="test.pdf",
    )

    assert len(result["findings"]) == 1
    assert len(result["filtered_mentions"]) == 1
    persisted = saved[-1]["findings"]
    assert {item["status"] for item in persisted} == {"detected", "filtered"}
    assert result["summary"]["detected_findings"] == 1
    assert result["summary"]["filtered_mentions"] == 1


def test_filtered_mentions_are_deduplicated_per_rule_and_page():
    from backend.red_flag_agent.agent import analyze_pages_detailed

    page = SimpleNamespace(
        page_number=77,
        text=(
            "There is no material weakness in internal control. "
            "The report confirms there is no material weakness in internal control."
        ),
    )
    findings, filtered = analyze_pages_detailed([page])
    assert findings == []
    assert len(filtered) == 1
    assert filtered[0]["original_category"] == "audit_control"
    assert filtered[0]["original_severity"] == "high"
    assert filtered[0]["page_number"] == 77
    assert filtered[0]["filter_reason"]
