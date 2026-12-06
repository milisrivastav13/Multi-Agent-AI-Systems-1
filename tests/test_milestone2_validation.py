import json
from pathlib import Path
from types import SimpleNamespace

from backend.extraction_agent import agent
from backend.extraction_agent.models import FinancialExtractionSchema
from backend.red_flag_agent.agent import analyze_pages


def test_golden_dataset_extraction_and_citations(monkeypatch, tmp_path):
    golden = json.loads(
        Path("tests/fixtures/financial_golden_dataset.json").read_text(encoding="utf-8")
    )
    text = (
        "CONSOLIDATED STATEMENTS OF OPERATIONS\n"
        "in millions\n"
        "2025 2024 2023\n"
        "Total net sales 800 900 1,000\n"
        "Total operating expenses 760 810 850\n"
        "Net income 40 90 150\n"
        "See accompanying notes to consolidated financial statements\n"
    )
    monkeypatch.setattr(
        agent, "extract_text",
        lambda path: [SimpleNamespace(page_number=1, text=text)]
    )
    source = tmp_path / "synthetic-report.txt"
    source.write_text("synthetic", encoding="utf-8")

    result = agent.extract_financials(source, "golden-test")
    FinancialExtractionSchema.model_validate(result.to_dict())

    assert [m.value for m in result.revenue] == golden["revenue"]
    assert result.revenue[0].page_number == 1
    assert result.revenue[0].citation["page_number"] == 1
    assert result.revenue[0].citation["text"]
    assert result.ratios.profit_margin == golden["expected_latest_profit_margin"]
    assert result.revenue_trend.percentage_change == golden["expected_revenue_change_percent"]


def test_bylaws_restatement_is_not_a_financial_red_flag():
    page = SimpleNamespace(
        page_number=4,
        text="The company amended and restated its bylaws during the year."
    )
    assert analyze_pages([page]) == []


def test_financial_restatement_is_flagged():
    page = SimpleNamespace(
        page_number=7,
        text="The company restated its previously issued financial statements."
    )
    findings = analyze_pages([page])
    assert any(f["category"] == "financial_anomaly" for f in findings)


def test_revenue_decline_is_flagged_from_extracted_data():
    page = SimpleNamespace(page_number=1, text="Financial overview.")
    data = {
        "revenue": [
            {"fiscal_period": "FY2024", "value": 1000},
            {"fiscal_period": "FY2025", "value": 850},
        ],
        "net_profit": [],
    }
    findings = analyze_pages([page], data)
    assert any(f["category"] == "revenue_decline" for f in findings)


def test_profit_margin_deterioration_is_flagged():
    page = SimpleNamespace(page_number=1, text="Financial overview.")
    data = {
        "revenue": [
            {"fiscal_period": "FY2024", "value": 1000},
            {"fiscal_period": "FY2025", "value": 1000},
        ],
        "net_profit": [
            {"fiscal_period": "FY2024", "value": 150},
            {"fiscal_period": "FY2025", "value": 80},
        ],
    }
    findings = analyze_pages([page], data)
    assert any(f["category"] == "falling_margins" for f in findings)


def test_company_agnostic_narrative_depreciation_extraction():
    page = SimpleNamespace(
        page_number=12,
        text=(
            "Depreciation and amortization expense was $30.2 billion, "
            "$32.1 billion, and $41.9 billion in 2025, 2024, and 2023, respectively."
        ),
    )
    metrics = agent._extract_narrative_depreciation([page])
    assert [item.value for item in metrics] == [30.2, 32.1, 41.9]
    assert [item.fiscal_period for item in metrics] == ["FY2025", "FY2024", "FY2023"]


def test_indian_financial_year_labels_use_ending_year():
    assert agent._extract_years("2025-26 2024-25 2023-24") == [2026, 2025, 2024]


def test_company_name_excludes_executive_title():
    page = SimpleNamespace(
        page_number=1,
        text="Doug McMillon President and Chief Executive Officer Walmart Inc",
    )
    assert agent._extract_company_name([page]) == "Walmart Inc"


def test_table_periods_do_not_borrow_unrelated_page_years():
    text = (
        "Annual report for FY2025\n"
        "Management discussion and analysis\n"
        "Total assets 260823 252399 243197"
    )
    assert agent._get_table_periods(text, 3, row_index=2) == []


def test_table_periods_use_nearby_header():
    text = "2025 2024 2023\nTotal net sales 800 900 1000"
    assert agent._get_table_periods(text, 3, row_index=1) == [
        "FY2025", "FY2024", "FY2023"
    ]
