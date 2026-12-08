"""Focused tests for the Financial Comparison Agent."""

from unittest.mock import AsyncMock, patch

import pytest

from backend.comparison_agent import (
    ComparisonDatabaseError,
    ComparisonDifference,
    ComparisonNotFoundError,
    ComparisonResult,
    ComparisonUnavailableError,
    ComparisonValue,
    ComparisonValidationError,
    MetricComparison,
    compare_documents,
)
from backend.comparison_agent.models import ComparisonRequest


def extraction_payload(
    company="Test Company",
    revenue=None,
    net_profit=None,
    liabilities=None,
):
    return {
        "document_id": "",
        "company_name": company,
        "revenue": revenue or [],
        "expenses": [],
        "net_profit": net_profit or [],
        "total_assets": [],
        "liabilities": liabilities or [],
        "ebitda": [],
        "ratios": {
            "profit_margin": None,
            "current_ratio": None,
            "debt_to_equity": None,
        },
        "revenue_trend": None,
        "extraction_errors": [],
    }


def metric(value, period="FY2024", unit="USD millions", page=1, raw="Revenue 100"):
    return {
        "value": value,
        "unit": unit,
        "fiscal_period": period,
        "page_number": page,
        "raw_text": raw,
    }


def mock_db(document_ids, payloads):
    documents = {
        document_id: {
            "document_id": document_id,
            "filename": f"{document_id}.pdf",
            "company_name": payload["company_name"],
        }
        for document_id, payload in zip(document_ids, payloads)
    }
    extractions = {
        document_id: {
            "document_id": document_id,
            "status": "completed",
            "error": None,
            "extracted_at": "2026-01-01",
            "result": payload,
        }
        for document_id, payload in zip(document_ids, payloads)
    }

    return (
        AsyncMock(side_effect=lambda document_id: documents.get(document_id)),
        AsyncMock(side_effect=lambda document_id: extractions.get(document_id)),
    )


@pytest.mark.asyncio
async def test_validates_minimum_documents():
    with pytest.raises(ComparisonValidationError, match="At least two"):
        await compare_documents(ComparisonRequest(document_ids=["a"]))


@pytest.mark.asyncio
async def test_rejects_empty_document_id():
    with pytest.raises(ComparisonValidationError, match="non-empty"):
        await compare_documents(ComparisonRequest(document_ids=["a", " "]))


@pytest.mark.asyncio
async def test_rejects_duplicate_document_ids():
    with pytest.raises(ComparisonValidationError, match="Duplicate"):
        await compare_documents(ComparisonRequest(document_ids=["a", "a"]))


@pytest.mark.asyncio
async def test_document_not_found():
    get_document = AsyncMock(return_value=None)
    get_extraction = AsyncMock(return_value=None)
    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        with pytest.raises(ComparisonValidationError, match="Document not found"):
            await compare_documents(ComparisonRequest(document_ids=["a", "b"]))


@pytest.mark.asyncio
async def test_extraction_not_found():
    get_document = AsyncMock(return_value={"filename": "a.pdf"})
    get_extraction = AsyncMock(return_value=None)
    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        with pytest.raises(ComparisonValidationError, match="extraction result not found"):
            await compare_documents(ComparisonRequest(document_ids=["a", "b"]))


@pytest.mark.asyncio
async def test_failed_extraction_status():
    get_document = AsyncMock(return_value={"filename": "a.pdf"})
    get_extraction = AsyncMock(return_value={"status": "failed", "error": "parse error"})
    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        with pytest.raises(ComparisonValidationError, match="not successful"):
            await compare_documents(ComparisonRequest(document_ids=["a", "b"]))


@pytest.mark.asyncio
async def test_database_retrieval_error():
    get_document = AsyncMock(side_effect=RuntimeError("database unavailable"))
    get_extraction = AsyncMock(return_value=None)
    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        with pytest.raises(ComparisonValidationError, match="Database retrieval failed"):
            await compare_documents(ComparisonRequest(document_ids=["a", "b"]))


@pytest.mark.asyncio
async def test_matching_period_absolute_and_percentage_difference():
    payload_a = extraction_payload(
        "Company A", revenue=[metric(120, "FY2024", "USD millions", 3, "Revenue A")]
    )
    payload_b = extraction_payload(
        "Company B", revenue=[metric(100, "FY2024", "USD millions", 4, "Revenue B")]
    )
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    assert result.document_ids == ["a", "b"]
    assert result.companies == ["Company A", "Company B"]
    assert revenue.differences[0].absolute_difference == 20_000_000
    assert revenue.differences[0].percentage_difference == 20.0
    assert revenue.values[0].raw_text == "Revenue A"
    assert revenue.values[0].page_number == 3


@pytest.mark.asyncio
async def test_different_scales_are_normalized():
    payload_a = extraction_payload("A", revenue=[metric(1, "FY2024", "USD billions")])
    payload_b = extraction_payload("B", revenue=[metric(800, "FY2024", "USD millions")])
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    difference = revenue.differences[0]
    assert difference.absolute_difference == 200_000_000


@pytest.mark.asyncio
async def test_different_fiscal_periods_are_not_compared():
    payload_a = extraction_payload("A", revenue=[metric(120, "FY2024")])
    payload_b = extraction_payload("B", revenue=[metric(130, "FY2025")])
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    assert revenue.differences == []
    assert any("missing" in warning.lower() for warning in revenue.warnings)


@pytest.mark.asyncio
async def test_currency_mismatch_warns():
    payload_a = extraction_payload("A", revenue=[metric(120, "FY2024", "USD millions")])
    payload_b = extraction_payload("B", revenue=[metric(100, "FY2024", "EUR millions")])
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    difference = revenue.differences[0]
    assert difference.absolute_difference is None
    assert "Currency mismatch" in difference.warning


@pytest.mark.asyncio
async def test_missing_metric_is_explicit_and_unavailable():
    payload_a = extraction_payload("A")
    payload_b = extraction_payload("B", revenue=[metric(100)])
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    missing_a = next(value for value in revenue.values if value.document_id == "a")
    assert missing_a.available is False
    assert missing_a.value is None
    assert any("missing" in warning.lower() for warning in revenue.warnings)


@pytest.mark.asyncio
async def test_zero_denominator_skips_percentage_difference():
    payload_a = extraction_payload("A", revenue=[metric(120)])
    payload_b = extraction_payload("B", revenue=[metric(0)])
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    difference = revenue.differences[0]
    assert difference.absolute_difference == 120_000_000
    assert difference.percentage_difference is None
    assert "denominator" in difference.warning


@pytest.mark.asyncio
async def test_unknown_unit_is_not_normalized():
    payload_a = extraction_payload("A", revenue=[metric(120, unit="Unknown")])
    payload_b = extraction_payload("B", revenue=[metric(100, unit="Unknown")])
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    assert revenue.differences[0].absolute_difference is None
    assert "currency information" in revenue.differences[0].warning.lower()


@pytest.mark.asyncio
async def test_multiple_fiscal_periods_are_supported():
    payload_a = extraction_payload(
        "A",
        revenue=[metric(100, "FY2023"), metric(120, "FY2024")],
    )
    payload_b = extraction_payload(
        "B",
        revenue=[metric(90, "FY2023"), metric(110, "FY2024")],
    )
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    periods = {difference.fiscal_period for difference in revenue.differences}
    assert periods == {"FY2023", "FY2024"}


@pytest.mark.asyncio
async def test_missing_provenance_is_preserved_as_none():
    payload_a = extraction_payload("A", revenue=[{
        "value": 120,
        "unit": None,
        "fiscal_period": None,
        "page_number": None,
        "raw_text": None,
    }])
    payload_b = extraction_payload("B", revenue=[metric(100)])
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    unspecified = next(
        value for value in revenue.values
        if value.document_id == "a" and value.value == 120
    )
    assert unspecified.unit is None
    assert unspecified.page_number is None
    assert unspecified.raw_text is None


@pytest.mark.asyncio
async def test_three_documents_produce_all_pairwise_differences():
    payloads = [
        extraction_payload("A", revenue=[metric(100)]),
        extraction_payload("B", revenue=[metric(90)]),
        extraction_payload("C", revenue=[metric(80)]),
    ]
    get_document, get_extraction = mock_db(["a", "b", "c"], payloads)

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(
            ComparisonRequest(document_ids=["a", "b", "c"])
        )

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    assert len(revenue.differences) == 3
    assert {(item.document_id_a, item.document_id_b) for item in revenue.differences} == {
        ("a", "b"), ("a", "c"), ("b", "c")
    }


@pytest.mark.asyncio
async def test_duplicate_values_for_period_are_not_silently_overwritten():
    payload_a = extraction_payload(
        "A",
        revenue=[metric(120), metric(115)],
    )
    payload_b = extraction_payload("B", revenue=[metric(100)])
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    assert len(revenue.differences) == 0
    assert len([item for item in revenue.values if item.document_id == "a"]) == 2
    assert any("multiple values" in warning for warning in revenue.warnings)


@pytest.mark.asyncio
async def test_unspecified_period_values_are_never_compared():
    payload_a = extraction_payload("A", revenue=[metric(120, period=None)])
    payload_b = extraction_payload("B", revenue=[metric(100, period=None)])
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    assert revenue.differences == []
    assert any("without a fiscal period" in warning for warning in revenue.warnings)


@pytest.mark.asyncio
async def test_missing_extraction_status_is_not_treated_as_success():
    get_document = AsyncMock(return_value={"filename": "a.pdf"})
    get_extraction = AsyncMock(return_value={"result": extraction_payload()})
    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        with pytest.raises(ComparisonUnavailableError, match="status: missing"):
            await compare_documents(ComparisonRequest(document_ids=["a", "b"]))


@pytest.mark.asyncio
async def test_missing_extraction_result_data_is_rejected():
    get_document = AsyncMock(return_value={"filename": "a.pdf"})
    get_extraction = AsyncMock(
        return_value={"status": "completed", "result": {"company_name": "A"}}
    )
    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        with pytest.raises(ComparisonUnavailableError, match="does not contain"):
            await compare_documents(ComparisonRequest(document_ids=["a", "b"]))


@pytest.mark.asyncio
async def test_non_finite_metric_is_unavailable_not_json_nan():
    payload_a = extraction_payload("A", revenue=[metric(float("nan"))])
    payload_b = extraction_payload("B", revenue=[metric(100)])
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    assert revenue.values[0].value is None
    assert revenue.unavailable is False
    assert revenue.differences[0].absolute_difference is None
    assert "unavailable" in revenue.differences[0].warning


@pytest.mark.asyncio
async def test_ambiguous_dollar_symbol_is_not_assumed_to_be_usd():
    payload_a = extraction_payload("A", revenue=[metric(120, unit="$ millions")])
    payload_b = extraction_payload("B", revenue=[metric(100, unit="$ millions")])
    get_document, get_extraction = mock_db(["a", "b"], [payload_a, payload_b])

    with patch(
        "backend.comparison_agent.agent.get_document_by_id", get_document
    ), patch(
        "backend.comparison_agent.agent.get_financial_extraction", get_extraction
    ):
        result = await compare_documents(ComparisonRequest(document_ids=["a", "b"]))

    revenue = next(item for item in result.comparisons if item.metric_name == "Revenue")
    assert revenue.values[0].currency is None
    assert revenue.values[0].normalized_value is None
    assert revenue.differences[0].absolute_difference is None


def test_comparison_package_exports_public_types():
    assert ComparisonRequest
    assert ComparisonResult
    assert ComparisonValue
    assert ComparisonDifference
    assert MetricComparison


def test_comparison_models_serialize_to_json_compatible_dicts():
    result = ComparisonResult(
        document_ids=["a", "b"],
        companies=["A", "B"],
        comparisons=[
            MetricComparison(
                metric_name="Revenue",
                values=[
                    ComparisonValue(
                        document_id="a",
                        company_name="A",
                        fiscal_period="FY2024",
                        value=10.0,
                        details={"source": "extraction"},
                    )
                ],
                differences=[
                    ComparisonDifference(
                        document_id_a="a",
                        document_id_b="b",
                        company_a="A",
                        company_b="B",
                        fiscal_period="FY2024",
                        absolute_difference=2.0,
                    )
                ],
            )
        ],
    )

    serialized = result.to_dict()
    assert serialized["comparisons"][0]["values"][0]["details"] == {
        "source": "extraction"
    }
    assert serialized["comparisons"][0]["differences"][0]["absolute_difference"] == 2.0


def test_comparison_api_success(client):
    from backend.api import documents as documents_api

    result = ComparisonResult(
        document_ids=["a", "b"],
        companies=["A", "B"],
        comparisons=[
            MetricComparison(
                metric_name="Revenue",
                values=[
                    ComparisonValue(
                        document_id="a",
                        company_name="A",
                        fiscal_period="FY2024",
                        value=100.0,
                    )
                ],
            )
        ],
    )
    with patch.object(
        documents_api,
        "compare_documents",
        AsyncMock(return_value=result),
    ) as compare:
        response = client.post(
            "/api/documents/compare",
            json={"document_ids": ["a", "b"]},
        )

    assert response.status_code == 200
    assert response.json()["document_ids"] == ["a", "b"]
    assert response.json()["comparisons"][0]["values"][0]["value"] == 100.0
    compare.assert_awaited_once()


def test_comparison_api_invalid_request_returns_400(client):
    response = client.post(
        "/api/documents/compare",
        json={"document_ids": ["a"]},
    )
    assert response.status_code == 400
    assert "At least two" in response.json()["detail"]


def test_comparison_api_unexpected_error_returns_500(client):
    from backend.api import documents as documents_api

    with patch.object(
        documents_api,
        "compare_documents",
        AsyncMock(side_effect=RuntimeError("unexpected failure")),
    ):
        response = client.post(
            "/api/documents/compare",
            json={"document_ids": ["a", "b"]},
        )

    assert response.status_code == 500
    assert response.json()["detail"] == "Financial comparison could not be completed."


@pytest.mark.parametrize(
    ("error", "status_code"),
    [
        (ComparisonNotFoundError("Document not found: x"), 404),
        (ComparisonUnavailableError("Extraction is pending"), 409),
        (ComparisonDatabaseError("Database retrieval failed"), 503),
        (ComparisonValidationError("Duplicate document IDs"), 400),
    ],
)
def test_comparison_api_maps_agent_errors(client, error, status_code):
    from backend.api import documents as documents_api

    with patch.object(
        documents_api,
        "compare_documents",
        AsyncMock(side_effect=error),
    ):
        response = client.post(
            "/api/documents/compare",
            json={"document_ids": ["a", "b"]},
        )

    assert response.status_code == status_code
