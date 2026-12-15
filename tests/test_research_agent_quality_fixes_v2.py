from backend.research_agent.models import RetrievedChunk
from backend.research_agent.synthesiser import (
    _financial_answer,
    _qualitative_answer,
    _statement_type,
)


def chunk(text, page=1):
    return RetrievedChunk(
        text=text,
        document_id="test-document",
        page_number=page,
        raw_metadata={"original_filename": "test-report.pdf"},
    )


def test_amazon_consolidated_net_sales_fy2025():
    item = chunk(
        """AMAZON.COM, INC. CONSOLIDATED STATEMENTS OF OPERATIONS
        (in millions)
        2025 2024 2023
        Net sales 716,924 637,959 574,785
        Net income 77,670 59,248 30,425"""
    )
    answer = _financial_answer(
        [item], "What was the consolidated revenue for FY2025?"
    )
    assert answer is not None
    assert "716,924" in answer
    assert "million" in answer


def test_amazon_consolidated_net_income_fy2025():
    item = chunk(
        """AMAZON.COM, INC. CONSOLIDATED STATEMENTS OF OPERATIONS
        (in millions)
        2025 2024 2023
        Net sales 716,924 637,959 574,785
        Net income 77,670 59,248 30,425"""
    )
    answer = _financial_answer(
        [item], "What was the consolidated net profit for FY2025?"
    )
    assert answer is not None
    assert "77,670" in answer


def test_year_must_exist_in_evidence():
    item = chunk(
        """CONSOLIDATED BALANCE SHEETS
        (in millions)
        Total assets 624,894 818,042
        December 31, 2024"""
    )
    answer = _financial_answer(
        [item], "What were the consolidated total assets for FY2025?"
    )
    assert answer is not None
    assert "No verified" in answer
    assert "818,042" not in answer


def test_standalone_is_not_used_for_consolidated_answer():
    item = chunk(
        """STANDALONE STATEMENT OF PROFIT AND LOSS
        Revenue from operations 100 120"""
    )
    answer = _financial_answer(
        [item], "What was the consolidated revenue for FY2025?"
    )
    assert answer is not None
    assert "No verified" in answer
    assert "100" not in answer


def test_statement_type_recognises_amazon_operations_heading():
    assert _statement_type(
        "AMAZON.COM, INC. CONSOLIDATED STATEMENTS OF OPERATIONS"
    ) == "consolidated"


def test_qualitative_risk_answer_uses_relevant_paragraph():
    item = chunk(
        """The company faces risks from cybersecurity incidents,
        changing regulatory requirements and intense competition.
        These factors may affect operations and financial performance."""
    )
    answer = _qualitative_answer(
        [item], "What are the main business risks?"
    )
    assert answer is not None
    assert "cybersecurity" in answer.lower()
    assert "competition" in answer.lower()


def test_short_revenue_question_uses_latest_verified_year_and_keeps_bases_separate():
    consolidated = chunk(
        """INFOSYS LIMITED CONSOLIDATED STATEMENT OF PROFIT AND LOSS
        (In INR crores)
        2024 2023
        Revenue from operations 153670 146767""",
        page=29,
    )
    standalone = chunk(
        """INFOSYS LIMITED STANDALONE STATEMENT OF PROFIT AND LOSS
        (In INR crores)
        2024 2023
        Revenue from operations 128933 124014""",
        page=31,
    )
    answer = _financial_answer(
        [consolidated, standalone], "What is the total revenue?"
    )
    assert answer is not None
    assert "FY2024" in answer
    assert "Consolidated: 153,670 crore" in answer
    assert "Standalone: 128,933 crore" in answer
    assert "146,767" not in answer


def test_short_revenue_question_does_not_claim_a_basis_when_only_one_is_found():
    item = chunk(
        """ACME CONSOLIDATED STATEMENT OF PROFIT AND LOSS
        (in millions)
        2025 2024
        Revenue 700 650"""
    )
    answer = _financial_answer([item], "What is revenue?")
    assert answer is not None
    assert "consolidated total revenue for fy2025" in answer.lower()
    assert "None" not in answer
