from backend.research_agent.models import (
    RetrievedChunk,
    SubQuestion,
    SubQuestionResult,
    ResearchResult,
)
from backend.research_agent.synthesiser import (
    _best_lines,
    _detect_concept,
    _answer_one,
    synthesise_answer,
)
from backend.research_agent.retriever import _normalise_text


def make_chunk(text, page=288, score=0.95):
    return RetrievedChunk(
        text=text,
        document_id="test_document",
        score=score,
        page_number=page,
        raw_metadata={
            "document_id": "test_document",
            "original_filename": "annual_report.pdf",
            "page_number": page,
        },
    )


def test_financial_concept_detection():
    assert _detect_concept(
        "What was consolidated revenue for FY2026?"
    ) == "revenue"

    assert _detect_concept(
        "What was consolidated profit after tax?"
    ) == "net_profit"

    assert _detect_concept(
        "What were total expenses?"
    ) == "expenses"


def test_normalise_text_collapses_whitespace():
    assert _normalise_text("Revenue   from\noperations") == (
        "revenue from operations"
    )


def test_profit_after_tax_selected_not_profit_before_tax():
    text = (
        "Profit before tax 39,995 37,608 "
        "Tax expense 10,521 10,858 "
        "Profit for the year 29,474 26,750"
    )

    answer = _best_lines(
        text,
        "What was consolidated profit after tax for FY2026?",
    )

    assert "Profit for the year" in answer
    assert "29,474" in answer
    assert "Profit before tax" not in answer


def test_revenue_row_selected():
    text = (
        "Total income 1,82,972 1,66,590 "
        "Revenue from operations 1,78,650 1,62,990 "
        "Other income 4,322 3,600"
    )

    answer = _best_lines(
        text,
        "What was consolidated revenue for FY2026?",
    )

    assert "Revenue from operations" in answer
    assert "1,78,650" in answer


def test_total_expenses_row_selected():
    text = (
        "Employee benefit expenses 95,094 85,950 "
        "Total expenses 1,41,272 1,28,566 "
        "Profit before tax 39,995 37,608"
    )

    answer = _best_lines(
        text,
        "What were total expenses for FY2026?",
    )

    assert "Total expenses" in answer
    assert "1,41,272" in answer


def test_answer_contains_page_citation():
    sub_result = SubQuestionResult(
        sub_question=SubQuestion(
            text="What was profit after tax for FY2026?",
            index=0,
        ),
        chunks=[
            make_chunk(
                "Profit for the year 29,474 26,750",
                page=288,
            )
        ],
        answer="",
    )

    answer = _answer_one(sub_result)

    assert "29,474" in answer
    assert "annual_report.pdf" in answer
    assert "p.288" in answer


def test_answer_uses_real_newlines_for_multiple_chunks():
    sub_result = SubQuestionResult(
        sub_question=SubQuestion(
            text="What was revenue for FY2026?",
            index=0,
        ),
        chunks=[
            make_chunk(
               "Total revenue 1,78,650 1,62,990",
                page=288,
            ),
            make_chunk(
                "Revenue from operations 1,78,650 1,62,990",
                page=34,
                score=1.0,
            ),
        ],
        answer="",
    )

    answer = _answer_one(sub_result)

    assert "\\n" not in answer
    assert "\n" in answer


def test_synthesise_answer_populates_result():
    sub_result = SubQuestionResult(
        sub_question=SubQuestion(
            text="What was profit after tax for FY2026?",
            index=0,
        ),
        chunks=[
            make_chunk(
                "Profit for the year 29,474 26,750",
                page=288,
            )
        ],
        answer="",
    )

    result = ResearchResult(
        original_query="What was profit after tax for FY2026?",
        sub_questions=[
            sub_result.sub_question
        ],
        sub_results=[sub_result],
        final_answer="",
        document_id="test_document",
        errors=[],
    )

    updated = synthesise_answer(result)

    assert updated.final_answer
    assert "29,474" in updated.final_answer
    assert "p.288" in updated.final_answer
    assert sub_result.answer == updated.final_answer


def test_consolidated_pnl_expenses_preferred_over_summary():
    chunks = [
        make_chunk(
            """
            Consolidated Statement of Profit and Loss
            (In ₹ crore)
            Total expenses 1,41,688 1,28,982
            """,
            page=288,
        ),
        make_chunk(
            """
            Standalone Consolidated
            2026 2025 (%) 2026 2025 (%)
            Total expenses 1,15,200 1,05,712 9.0 1,41,272 1,28,566 9.9
            Finance cost 207 221 (6.3) 416 416
            """,
            page=34,
        ),
    ]

    sub_result = SubQuestionResult(
        sub_question=SubQuestion(
            text="What were consolidated total expenses for FY2026?",
            index=0,
        ),
        chunks=chunks,
    )

    answer = _answer_one(sub_result)

    assert "1,41,688" in answer
    assert "1,41,272" in answer
    assert "finance cost" in answer.lower()
    assert "p.288" in answer
    assert "p.34" in answer


def test_consolidated_revenue_selects_fy2026():
    chunk = make_chunk(
        """
        Consolidated Statement of Profit and Loss
        (In ₹ crore)
        Revenue from operations 2.18 1,78,650 1,62,990
        """,
        page=288,
    )

    sub_result = SubQuestionResult(
        sub_question=SubQuestion(
            text="What was consolidated revenue for FY2026?",
        ),
        chunks=[chunk],
    )

    answer = _answer_one(sub_result)

    assert "1,78,650" in answer
    assert "1,62,990" not in answer
    assert "p.288" in answer


def test_consolidated_pat_selects_profit_for_year():
    chunk = make_chunk(
        """
        Consolidated Statement of Profit and Loss
        (In ₹ crore)
        Profit before tax 39,995 37,608
        Profit for the year 29,474 26,750
        """,
        page=288,
    )

    sub_result = SubQuestionResult(
        sub_question=SubQuestion(
            text="What was consolidated profit after tax for FY2026?",
        ),
        chunks=[chunk],
    )

    answer = _answer_one(sub_result)

    assert "29,474" in answer
    assert "37,608" not in answer
    assert "p.288" in answer


def test_standalone_statement_not_used_for_consolidated_answer():
    chunk = make_chunk(
        """
        Standalone Statement of Profit and Loss
        (In ₹ crore)
        Revenue from operations 1,48,819 1,36,592
        """,
        page=210,
    )

    sub_result = SubQuestionResult(
        sub_question=SubQuestion(
            text="What was consolidated revenue for FY2026?",
        ),
        chunks=[chunk],
    )

    answer = _answer_one(sub_result)

    assert "1,48,819" not in answer
    assert "clear numerical answer" in answer.lower()

def test_standalone_revenue_selected_from_combined_table():
    chunk = make_chunk(
        """
        Standalone Consolidated
        2026 2025 (%) 2026 2025 (%)
        Revenue from operations 148819 136592 9.0 178650 162990 9.6
        """,
        page=34,
    )

    sub_result = SubQuestionResult(
        sub_question=SubQuestion(
            text="What was standalone revenue for FY2026?",
            index=0,
        ),
        chunks=[chunk],
    )

    answer = _answer_one(sub_result)

    assert "148819" in answer
    assert "178650" not in answer
    assert "p.34" in answer
