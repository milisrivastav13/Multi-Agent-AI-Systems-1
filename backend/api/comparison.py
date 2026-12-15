"""API endpoints for financial document comparison."""

import logging
import re

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from typing import Literal

from backend.comparison_agent.agent import (
    ComparisonDatabaseError,
    ComparisonNotFoundError,
    ComparisonUnavailableError,
    ComparisonValidationError,
    compare_documents,
)
from backend.comparison_agent.models import ComparisonRequest
from backend.comparison_agent.pdf_report import build_comparison_report_pdf
from backend.database.db import get_document_by_id_for_owner

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/documents",
    tags=["financial-comparison"],
)


class CompareDocumentsBody(BaseModel):
    document_ids: list[str] = Field(min_length=2)
    comparison_mode: Literal["company", "year"] = "company"

    @field_validator("document_ids")
    @classmethod
    def validate_document_ids(cls, values):
        cleaned = [
            value.strip()
            for value in values
            if isinstance(value, str)
        ]

        if len(cleaned) < 2:
            raise ValueError("Select at least two documents.")

        if any(not value for value in cleaned):
            raise ValueError("Document IDs cannot be empty.")

        if len(set(cleaned)) != len(cleaned):
            raise ValueError("Duplicate document IDs are not allowed.")

        return cleaned


def _clean_company_name(value):
    if not isinstance(value, str):
        return None

    value = re.sub(r"\s+", " ", value).strip()

    if not value:
        return None

    unavailable = {
        "company details unavailable",
        "company not identified",
        "unknown",
        "n/a",
        "none",
        "null",
    }

    if value.casefold() in unavailable:
        return None

    return value.casefold()


def _get_periods(result):
    periods = set()

    for metric in result.comparisons:
        for value in metric.values:
            period = getattr(value, "fiscal_period", None)

            if period:
                normalized = str(period).strip()

                if normalized and normalized.casefold() not in {
                    "unspecified period",
                    "not period-specific",
                    "unknown",
                }:
                    periods.add(normalized.casefold())

    return periods


@router.post("/compare")
async def compare_financial_documents(
    body: CompareDocumentsBody,
    request: Request,
):
    """Compare only documents owned by the authenticated user."""

    owner_id = request.state.current_user.id

    for document_id in body.document_ids:
        document = await get_document_by_id_for_owner(document_id, owner_id)
        if not document:
            raise HTTPException(status_code=404, detail="Document not found")

    comparison_request = ComparisonRequest(
        document_ids=body.document_ids
    )

    try:
        result = await compare_documents(comparison_request)

        company_names = [
            _clean_company_name(name)
            for name in result.companies
        ]

        identified_names = {
            name for name in company_names if name
        }

        if body.comparison_mode == "company":
            if len(identified_names) == 1 and len(result.companies) >= 2:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Company Benchmarking requires reports from "
                        "different companies. The selected reports appear "
                        "to belong to the same identified company."
                    ),
                )

            if len(identified_names) < 2:
                result.warnings.append(
                    "Some company names could not be verified from the "
                    "uploaded reports. Review the source documents before "
                    "drawing company-level conclusions."
                )

        elif body.comparison_mode == "year":
            if len(identified_names) > 1:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Year-wise Analysis requires reports belonging to "
                        "the same company. The selected reports contain "
                        "different identified company names."
                    ),
                )

            periods = _get_periods(result)

            if len(periods) < 2:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "At least two distinct fiscal reporting periods "
                        "must be extracted to perform Year-wise Analysis. "
                        "Please check the reporting-year information in "
                        "the selected documents."
                    ),
                )

        response = result.to_dict()
        response["comparison_mode"] = body.comparison_mode

        response["comparison_label"] = (
            "Company Benchmarking"
            if body.comparison_mode == "company"
            else "Year-wise Analysis"
        )

        response["identified_company_count"] = len(identified_names)
        response["identified_period_count"] = len(_get_periods(result))

        return response

    except HTTPException:
        raise

    except ComparisonNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except ComparisonUnavailableError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    except ComparisonDatabaseError as exc:
        logger.exception("Comparison database error")
        raise HTTPException(
            status_code=503,
            detail="Unable to retrieve saved financial extraction results.",
        ) from exc

    except ComparisonValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        logger.exception("Unexpected financial comparison error")
        raise HTTPException(
            status_code=500,
            detail="Financial comparison failed unexpectedly.",
        ) from exc


@router.post("/compare/pdf")
async def download_comparison_pdf(body: CompareDocumentsBody, request: Request):
    """Generate a PDF from the validated financial comparison."""
    try:
        comparison = await compare_financial_documents(body, request)
        pdf_bytes = build_comparison_report_pdf(comparison)

        if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF"):
            raise ValueError("Invalid PDF output from comparison report generator.")

        filename = (
            "finsight-year-wise-analysis.pdf"
            if body.comparison_mode == "year"
            else "finsight-company-benchmarking.pdf"
        )

        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Comparison PDF generation failed")
        raise HTTPException(
            status_code=500,
            detail="Unable to generate the comparison PDF.",
        ) from exc
