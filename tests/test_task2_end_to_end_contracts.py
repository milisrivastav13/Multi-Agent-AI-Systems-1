"""Task 2 regression contracts for extraction provenance and report integration."""

from types import SimpleNamespace


def test_balance_sheet_continuation_page_prefers_total_group_equity(monkeypatch):
    import backend.extraction_agent.agent as extraction_agent

    pages = [
        SimpleNamespace(
            page_number=1,
            text=(
                "Infosys Limited Integrated Annual Report\n"
                "Consolidated Balance Sheet\n"
                "(In INR crores)\n"
                "As at March 31, 2024 2023\n"
                "Total assets\n1000\n900\n"
            ),
        ),
        SimpleNamespace(
            page_number=2,
            text=(
                "Equity and liabilities\n"
                "As at March 31, 2024 2023\n"
                "Total equity attributable to equity holders of the Company 700 600\n"
                "Non-controlling interests 50 40\n"
                "Total equity 750 640\n"
                "Total equity and liabilities 1000 900\n"
            ),
        ),
    ]
    monkeypatch.setattr(extraction_agent, "extract_text", lambda _path: pages)

    result = extraction_agent.extract_financials("synthetic-annual-report.pdf", "task2-test")

    by_period = {
        (item.fiscal_period, item.statement_basis): item
        for item in result.liabilities
    }
    fy24 = by_period[("FY2024", "consolidated")]
    fy23 = by_period[("FY2023", "consolidated")]

    assert fy24.value == 250.0
    assert fy23.value == 260.0
    assert [part["page_number"] for part in fy24.citation["components"]] == [1, 2]
    assert [part["metric"] for part in fy24.citation["components"]] == [
        "total_assets", "total_equity"
    ]


def test_report_pdf_has_all_required_task2_sections_and_no_fake_forecast():
    from backend.report_agent.agent import build_comprehensive_report, build_report_pdf

    report = build_comprehensive_report(
        document={"document_id": "doc-1", "filename": "annual-report.pdf", "company_name": "Example Limited"},
        extraction={
            "status": "completed",
            "result": {
                "company_name": "Example Limited",
                "revenue": [{
                    "value": 100, "unit": "INR crores", "fiscal_period": "FY2024",
                    "page_number": 10, "raw_text": "Revenue from operations 100",
                }],
                "net_profit": [],
                "expenses": [],
                "total_assets": [],
                "liabilities": [],
                "ratios": {},
                "revenue_trend": {"periods": ["FY2023", "FY2024"], "values": [90, 100], "percentage_change": 11.11},
            },
        },
        red_flag_analysis={"status": "completed", "findings": []},
        company_comparison={
            "comparisons": [{
                "metric_name": "Revenue",
                "values": [{
                    "company_name": "Example Limited", "fiscal_period": "FY2024",
                    "value": 100, "unit": "INR crores", "page_number": 10,
                    "available": True,
                }],
            }],
        },
    )

    assert report["outlook"]["forecast"] is None
    assert report["company_comparison"]["comparisons"]
    pdf = build_report_pdf(report)
    pdf_text = pdf.decode("latin-1", errors="ignore")
    for section in (
        "EXECUTIVE SUMMARY",
        "KEY FINANCIALS",
        "RED FLAG ANALYSIS",
        "COMPANY COMPARISON",
        "OUTLOOK",
        "SOURCE EVIDENCE AND CITATIONS",
    ):
        assert section in pdf_text


def test_document_workflow_source_declares_sequential_agent_handoffs():
    from pathlib import Path
    import backend

    backend_root = Path(backend.__file__).resolve().parent
    workflow_source = (backend_root / "document_agent" / "workflow.py").read_text(encoding="utf-8")
    conversation_source = (backend_root / "conversational_agent" / "agent.py").read_text(encoding="utf-8")
    documents_api_source = (backend_root / "api" / "documents.py").read_text(encoding="utf-8")

    # Upload orchestration: Document -> Extraction -> Red Flag.
    assert 'graph.add_node("index", index_document)' in workflow_source
    assert 'graph.add_node("extract", extract_financial_data)' in workflow_source
    assert 'graph.add_node("red_flags", analyze_red_flags)' in workflow_source
    assert 'graph.add_edge("extract", "red_flags")' in workflow_source
    assert 'graph.add_edge(START, "index")' in workflow_source

    # Research -> Conversational, and Comparison -> Report integrations.
    assert "from backend.research_agent import build_retriever, run_research_query" in conversation_source
    assert "compare_documents" in documents_api_source
    assert "company_comparison=comparison" in documents_api_source
