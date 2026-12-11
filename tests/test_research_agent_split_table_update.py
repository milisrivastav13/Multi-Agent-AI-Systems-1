from backend.research_agent.models import RetrievedChunk
from backend.research_agent import synthesiser


def test_split_table_requires_explicit_requested_year():
    chunk = RetrievedChunk(
        text=(
            "ACME CONSOLIDATED BALANCE SHEETS\n"
            "Total assets $\n"
            "624,894\n"
            "818,042\n"
        ),
        document_id="test-doc",
        page_number=60,
    )

    result = synthesiser._split_table_financial_candidates(
        [chunk], "total_assets", 2025, "consolidated"
    )

    assert result == []


def test_split_table_refuses_ambiguous_row_alignment():
    chunk = RetrievedChunk(
        text=(
            "ACME CONSOLIDATED BALANCE SHEETS\n"
            "December 31, 2024 December 31, 2025\n"
            "Cash and cash equivalents\n"
            "Total assets\n"
            "100 200\n"
        ),
        document_id="test-doc",
        page_number=60,
    )

    result = synthesiser._split_table_financial_candidates(
        [chunk], "total_assets", 2025, "consolidated"
    )

    assert result == []


def test_split_table_accepts_exact_two_column_alignment():
    chunk = RetrievedChunk(
        text=(
            "ACME CONSOLIDATED BALANCE SHEETS\n"
            "December 31, 2024 December 31, 2025\n"
            "Cash and cash equivalents\n"
            "Total assets\n"
            "10,000 20,000\n"
            "624,894 818,042\n"
        ),
        document_id="test-doc",
        page_number=60,
        raw_metadata={"original_filename": "sample.pdf"},
    )

    result = synthesiser._split_table_financial_candidates(
        [chunk], "total_assets", 2025, "consolidated"
    )

    assert result
    assert result[0]["value"] == "818,042"
