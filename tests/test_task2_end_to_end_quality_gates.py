"""Task 2 regression gates: provenance, safe missing-data handling and PDF completeness."""

from backend.report_agent.agent import build_comprehensive_report, _build_pdf_pages, build_report_pdf


def test_report_keeps_missing_metrics_unavailable_instead_of_zero_filling():
    extraction = {
        "status": "completed",
        "result": {
            "company_name": "Example Limited",
            "revenue": [{
                "value": 1250.0,
                "unit": "INR crores",
                "fiscal_period": "FY2025",
                "page_number": 42,
                "raw_text": "Revenue from operations 1250",
                "statement_basis": "consolidated",
            }],
            "net_profit": [],
            "total_assets": [],
            "liabilities": [],
            "ratios": {},
        },
    }
    report = build_comprehensive_report(
        {"document_id": "doc-1", "filename": "example.pdf"},
        extraction,
        {"status": "not_available", "findings": []},
    )

    assert report["financial_analysis"]["revenue"][0]["value"] == 1250.0
    assert "Net Profit" in report["financial_analysis"]["missing_metrics"]
    assert "Total Assets" in report["financial_analysis"]["missing_metrics"]
    assert report["financial_analysis"]["ratios"]["current_ratio"] is None
    assert any("not estimated" in item.lower() for item in report["limitations"])


def test_pdf_report_contains_core_sections_and_source_evidence_section():
    extraction = {
        "status": "completed",
        "result": {
            "company_name": "Example Limited",
            "revenue": [{
                "value": 1250.0,
                "unit": "INR crores",
                "fiscal_period": "FY2025",
                "page_number": 42,
                "raw_text": "Revenue from operations 1250",
                "citation": {"page_number": 42, "text": "Revenue from operations 1250"},
                "statement_basis": "consolidated",
            }],
            "expenses": [], "net_profit": [], "total_assets": [],
            "current_assets": [], "liabilities": [], "current_liabilities": [],
            "shareholders_equity": [], "total_debt": [],
            "operating_income": [], "depreciation_amortization": [], "ebitda": [],
            "ratios": {},
        },
    }
    report = build_comprehensive_report(
        {"document_id": "doc-1", "filename": "example.pdf"},
        extraction,
        {"status": "completed", "findings": []},
    )
    pages = _build_pdf_pages(report)
    text = "\n".join("\n".join(page) for page in pages)

    for heading in (
        "Executive Summary", "Key Financials", "Red Flag Analysis",
        "Source Evidence and Citations", "Report Limitations",
    ):
        assert heading.lower() in text.lower()

    pdf = build_report_pdf(report)
    assert pdf.startswith(b"%PDF-")
    assert b"Revenue from operations 1250" in pdf


def test_report_balance_snapshot_does_not_mix_statement_bases():
    from backend.report_agent.agent import _latest_metric

    result = {
        "total_assets": [
            {"value": 137814, "unit": "INR crores", "fiscal_period": "FY2024", "statement_basis": "consolidated"},
            {"value": 114950, "unit": "INR crores", "fiscal_period": "FY2024", "statement_basis": "standalone"},
        ],
        "shareholders_equity": [
            {"value": 81176, "unit": "INR crores", "fiscal_period": "FY2024", "statement_basis": "standalone"},
            {"value": 88461, "unit": "INR crores", "fiscal_period": "FY2024", "statement_basis": "consolidated"},
        ],
    }
    assert _latest_metric(result, "total_assets")["value"] == 137814
    assert _latest_metric(result, "shareholders_equity")["value"] == 88461


def test_report_revenue_chart_uses_raw_values_with_matching_units():
    extraction = {
        "status": "completed",
        "result": {
            "company_name": "Example Limited",
            "revenue": [
                {"value": 153670, "unit": "INR crores", "fiscal_period": "FY2024", "statement_basis": "consolidated", "page_number": 29, "raw_text": "Revenue from operations 153670"},
                {"value": 146767, "unit": "INR crores", "fiscal_period": "FY2023", "statement_basis": "consolidated", "page_number": 29, "raw_text": "Revenue from operations 146767"},
                {"value": 128933, "unit": "INR crores", "fiscal_period": "FY2024", "statement_basis": "standalone", "page_number": 31, "raw_text": "Revenue from operations 128933"},
            ],
            "expenses": [], "net_profit": [], "total_assets": [],
            "current_assets": [], "liabilities": [], "current_liabilities": [],
            "shareholders_equity": [], "total_debt": [],
            "operating_income": [], "depreciation_amortization": [], "ebitda": [],
            "ratios": {},
            "revenue_trend": {"periods": ["FY2023", "FY2024"], "values": [1467670, 1536700], "direction": "increasing", "percentage_change": 4.7},
        },
    }
    report = build_comprehensive_report(
        {"document_id": "doc-2", "filename": "example.pdf"},
        extraction,
        {"status": "completed", "findings": []},
    )
    text = "\n".join("\n".join(page) for page in _build_pdf_pages(report))
    assert "Revenue \(INR crores\)" in text
    assert "153,670" in text and "146,767" in text
    assert "1,536,700" not in text
