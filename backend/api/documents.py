"""
Documents API Endpoints
Handles document upload, listing, retrieval, deletion,
document indexing, financial extraction, and Red Flag analysis.
"""

import asyncio
from datetime import datetime, timezone
import logging
import re
from pathlib import Path
from io import BytesIO
from pypdf import PdfReader, PdfWriter
from typing import Optional
from backend.report_agent.agent import (
    build_comprehensive_report,
    build_report_pdf,
)
from backend.comparison_agent.agent import compare_documents
from backend.comparison_agent.models import ComparisonRequest
from backend.api.comparison import CompareDocumentsBody, compare_financial_documents
from backend.comparison_agent.pdf_report import build_comparison_report_pdf

from fastapi import (
    APIRouter,
    BackgroundTasks,
    UploadFile,
    File,
    HTTPException,
    Query,
    Request,
    status,
)
from fastapi.responses import JSONResponse, Response

from backend.services.upload import process_upload, delete_file

from backend.database import (
    insert_document,
    get_all_documents,
    get_documents_filtered,
    get_document_by_id,
    delete_document as db_delete_document,
)

from backend.database.db import (
    update_document_status,
    get_red_flag_analysis,
    get_financial_extraction,
    save_financial_extraction,
    get_document_by_id_for_owner,
    get_documents_for_owner,
    delete_document_for_owner,
)

from backend.document_agent.workflow import run_document_workflow
from backend.extraction_agent import extract_financials


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/documents",
    tags=["documents"],
)


async def _report_comparison_for_owner(
    document_id: str,
    comparison_document_ids: list[str],
    owner_id: str,
):
    """Build an optional comparison payload after validating every document owner."""
    requested_ids = [document_id]
    requested_ids.extend(
        item.strip()
        for item in comparison_document_ids
        if isinstance(item, str) and item.strip()
    )
    requested_ids = list(dict.fromkeys(requested_ids))

    if len(requested_ids) == 1:
        return None

    for candidate_id in requested_ids:
        owned_document = await get_document_by_id_for_owner(candidate_id, owner_id)
        if not owned_document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="One or more comparison documents were not found in this workspace.",
            )

    result = await compare_documents(ComparisonRequest(document_ids=requested_ids))
    return result.to_dict()


# ============================================================
# LANGGRAPH DOCUMENT PROCESSING WORKFLOW
# ============================================================

async def _run_pipeline(
    file_path: str,
    document_id: str,
    filename: str,
):
    """Run Document Agent, Financial Extraction and Red Flag agents."""

    logger.info(
        "[pipeline] Starting LangGraph workflow for %s (ID: %s)",
        filename,
        document_id,
    )

    try:
        result = await run_document_workflow(
            file_path=file_path,
            document_id=document_id,
            filename=filename,
        )

        if not result.get("indexing_success"):
            logger.error(
                "[pipeline] Indexing failed for %s: %s",
                filename,
                result.get("errors", []),
            )
            return

        extraction = result.get("extraction_result", {})
        red_flags = result.get("red_flag_result", {})

        logger.info(
            "[pipeline] LangGraph workflow completed for %s. "
            "Extraction status=%s, Red Flag status=%s",
            filename,
            extraction.get("status", "completed"),
            red_flags.get("status", "unknown"),
        )

    except Exception:
        logger.exception(
            "[pipeline] LangGraph workflow failed for %s",
            filename,
        )
        await update_document_status(document_id, "failed")


# ============================================================
# UPLOAD DOCUMENT
# ============================================================

@router.post("/upload")
async def upload_document(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
):
    """Upload and schedule document processing."""

    try:
        logger.info("[upload] Upload request received: %s", file.filename)

        file_content = await file.read()
        file_size = len(file_content)

        logger.info("[upload] File size: %s bytes", file_size)

        result = await process_upload(
            file_content=file_content,
            filename=file.filename,
            file_size=file_size,
        )

        if not result.get("success"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=result.get("error", "Upload processing failed"),
            )

        document_id = result["document_id"]
        filename = result["filename"]
        file_type = result["file_type"]
        file_size = result["file_size"]
        file_path = result["file_path"]
        upload_date = result["upload_date"]

        db_success = await insert_document(
            document_id=document_id,
            filename=filename,
            file_type=file_type,
            file_size=file_size,
            file_path=file_path,
            status="uploaded",
            owner_id=request.state.current_user.id,
        )

        if not db_success:
            logger.error("[upload] Database insertion failed. Cleaning up file.")
            delete_file(Path(file_path))

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to store document metadata. File removed.",
            )

        background_tasks.add_task(
            _run_pipeline,
            file_path,
            document_id,
            filename,
        )

        logger.info(
            "[upload] Upload successful: %s (ID: %s)",
            filename,
            document_id,
        )

        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content={
                "status": "success",
                "message": (
                    "Document uploaded successfully. "
                    "AI analysis started in background."
                ),
                "document": {
                    "document_id": document_id,
                    "filename": filename,
                    "file_type": file_type,
                    "file_size": file_size,
                    "upload_date": upload_date,
                    "status": "uploaded",
                },
            },
        )

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception("[upload] Unexpected upload error")

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal server error: {str(exc)}",
        )

    finally:
        await file.close()


# ============================================================
# LIST DOCUMENTS
# ============================================================

@router.get("/")
async def list_documents(
    request: Request,
    status_filter: Optional[str] = Query(
        default=None,
        alias="status",
        description="Filter by document status",
    ),
    file_type: Optional[str] = Query(
        default=None,
        description="Filter by file type (PDF, DOCX, TXT)",
    ),
    search: Optional[str] = Query(
        default=None,
        description="Case-insensitive filename search",
    ),
):
    """List uploaded documents with optional filters."""

    try:
        documents = await get_documents_for_owner(
            owner_id=request.state.current_user.id,
            status=status_filter,
            file_type=file_type,
            search=search,
        )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "success",
                "count": len(documents),
                "documents": documents,
            },
        )

    except Exception as exc:
        logger.exception("[documents] Failed to list documents")

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch documents: {str(exc)}",
        )


# ============================================================
# GET DOCUMENT BY ID
# ============================================================

@router.get("/{document_id}")
async def get_document(document_id: str, request: Request):
    """Retrieve a specific document by its ID."""

    try:
        document = await get_document_by_id_for_owner(
            document_id, request.state.current_user.id
        )

        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Document not found: {document_id}",
            )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "success",
                "document": document,
            },
        )

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception("[documents] Failed to retrieve document")

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch document: {str(exc)}",
        )


# ============================================================
# RUN FINANCIAL EXTRACTION MANUALLY
# ============================================================

@router.post("/{document_id}/financials/run")
async def run_document_financials(document_id: str, request: Request):
    """
    Run Financial Extraction Agent for an already indexed document.
    Does not repeat indexing or execute the Red Flag Agent.
    """

    try:
        document = await get_document_by_id_for_owner(
            document_id, request.state.current_user.id
        )

        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found",
            )

        if document.get("status") != "indexed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Document must be indexed before financial extraction. "
                    f"Current status: {document.get('status')}"
                ),
            )

        file_path = Path(document["file_path"])

        if not file_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Original document file not found on disk",
            )

        logger.info(
            "[financials] Manual extraction started for %s",
            document_id,
        )

        result = await asyncio.to_thread(
            extract_financials,
            str(file_path),
            document_id,
        )

        result_data = result.to_dict()

        saved = await save_financial_extraction(
            document_id=document_id,
            result=result_data,
            status="completed",
        )

        if not saved:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Extraction completed but result could not be saved.",
            )

        logger.info(
            "[financials] Manual extraction completed for %s",
            document_id,
        )

        return {
            "document_id": document_id,
            "filename": document["filename"],
            "status": "completed",
            "result": result_data,
            "message": "Financial extraction completed and saved successfully.",
        }

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception(
            "[financials] Manual extraction failed for %s",
            document_id,
        )

        failure_result = {
            "status": "failed",
            "error": str(exc),
        }

        await save_financial_extraction(
            document_id=document_id,
            result=failure_result,
            status="failed",
            error=str(exc),
        )

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Financial extraction failed: {str(exc)}",
        )


# ============================================================
# GET FINANCIAL EXTRACTION
# ============================================================

@router.get("/{document_id}/financials")
async def get_document_financials(document_id: str, request: Request):
    """Retrieve persisted financial metrics for an uploaded document."""

    try:
        document = await get_document_by_id_for_owner(
            document_id, request.state.current_user.id
        )

        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found",
            )

        extraction = await get_financial_extraction(document_id)

        if not extraction:
            return {
                "document_id": document_id,
                "filename": document["filename"],
                "status": "pending",
                "result": None,
                "message": "Financial extraction has not completed yet.",
            }

        return {
            "document_id": document_id,
            "filename": document["filename"],
            **extraction,
        }

    except HTTPException:
        raise

    except Exception:
        logger.exception("[financials] Failed to retrieve extraction")

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve financial extraction.",
        )


# ============================================================

# ============================================================
# DOWNLOAD FINANCIAL ANALYSIS (JSON / PDF)
# ============================================================

def _financial_report_lines(filename: str, extraction: dict) -> list[str]:
    """Build a readable, citation-aware text representation for PDF export."""
    result = extraction.get("result") or {}
    lines = [
        "FINSIGHT AI - FINANCIAL ANALYSIS REPORT",
        f"Document: {filename}",
        f"Company / Entity: {result.get('company_name') or 'Not identified'}",
        f"Generated from saved extraction: {extraction.get('extracted_at') or 'Not available'}",
        "",
        "FINANCIAL METRICS",
    ]

    metric_labels = [
        ("revenue", "Revenue"),
        ("expenses", "Expenses"),
        ("net_profit", "Net Profit"),
        ("total_assets", "Total Assets"),
        ("current_assets", "Current Assets"),
        ("liabilities", "Total Liabilities"),
        ("current_liabilities", "Current Liabilities"),
        ("shareholders_equity", "Shareholders' Equity"),
        ("total_debt", "Total Debt"),
        ("operating_income", "Operating Income"),
        ("depreciation_amortization", "Depreciation & Amortization"),
        ("ebitda", "EBITDA / EBITDA Proxy"),
    ]

    for key, label in metric_labels:
        entries = result.get(key) or []
        lines.append(f"{label}:")
        if not isinstance(entries, list):
            entries = [entries]
        if not entries:
            lines.append("  Not found in the document")
            continue
        for item in entries:
            if not isinstance(item, dict):
                lines.append(f"  {item}")
                continue
            value = item.get("value")
            unit = item.get("unit") or ""
            period = item.get("fiscal_period") or "Period not identified"
            page = item.get("page_number")
            lines.append(f"  {period}: {value if value is not None else 'Not found'} {unit}".rstrip())
            citation = item.get("citation") or {}
            citation_text = citation.get("text") or item.get("raw_text")
            if page or citation_text:
                lines.append(f"    Source: page {page if page else 'not identified'}")
            if citation_text:
                lines.append(f"    Evidence: {citation_text}")

    lines.extend(["", "KEY FINANCIAL RATIOS"])
    ratios = result.get("ratios") or {}
    for key, label in [
        ("profit_margin", "Profit Margin"),
        ("current_ratio", "Current Ratio"),
        ("debt_to_equity", "Debt-to-Equity"),
    ]:
        value = ratios.get(key)
        if value is None:
            display_value = "Not available"
        elif key == "profit_margin":
            display_value = f"{float(value) * 100:.2f}%"
        else:
            display_value = f"{float(value):.4f}x"
        lines.append(f"{label}: {display_value}")

    lines.extend(["", "REVENUE TREND"])
    trend = result.get("revenue_trend") or {}
    if trend.get("periods") and trend.get("values"):
        for period, value in zip(trend["periods"], trend["values"]):
            lines.append(f"{period}: {value}")
        lines.append(f"Direction: {trend.get('direction') or 'Not available'}")
        lines.append(
            "Percentage change: "
            + str(trend.get("percentage_change")
                  if trend.get("percentage_change") is not None
                  else "Not available")
        )
    else:
        lines.append("Not available")

    lines.extend(["", "EXTRACTION NOTES"])
    errors = result.get("extraction_errors") or []
    if errors:
        lines.extend(f"- {error}" for error in errors)
    else:
        lines.append("No extraction warnings were recorded.")

    lines.extend([
        "",
        "Important: Values are automated extractions from the uploaded document.",
        "Review the cited source pages before relying on any value.",
    ])
    return lines


def _build_simple_pdf(lines: list[str]) -> bytes:
    """Create a small text PDF without adding a third-party dependency."""
    import textwrap

    wrapped = []
    for line in lines:
        if not line:
            wrapped.append("")
        else:
            wrapped.extend(textwrap.wrap(str(line), width=92) or [""])

    page_lines = [wrapped[i:i + 48] for i in range(0, len(wrapped), 48)] or [[]]
    objects = []
    page_object_ids = []
    next_id = 4

    # Object 1: catalog, 2: pages tree, 3: Helvetica font.
    objects.append("<< /Type /Catalog /Pages 2 0 R >>")
    objects.append("")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for page in page_lines:
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_object_ids.append(page_id)

        commands = ["BT", "/F1 9 Tf", "48 790 Td", "12 TL"]
        for line in page:
            safe = str(line).encode("latin-1", "replace").decode("latin-1")
            safe = safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            commands.append(f"({safe}) Tj")
            commands.append("T*")
        commands.append("ET")
        stream = "\n".join(commands).encode("latin-1")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        )
        objects.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1")
            + stream
            + b"\nendstream"
        )

    kids = " ".join(f"{obj_id} 0 R" for obj_id in page_object_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_object_ids)} >>"

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode("ascii"))
        if isinstance(obj, bytes):
            output.extend(obj)
        else:
            output.extend(obj.encode("latin-1"))
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF".encode("ascii")
    )
    return bytes(output)


@router.get("/{document_id}/financials/download")
async def download_financial_analysis(
    document_id: str,
    request: Request,
    format: str = Query(default="json", pattern="^(json|pdf)$"),
):
    """Download the complete saved financial extraction as JSON or PDF."""
    document = await get_document_by_id_for_owner(
            document_id, request.state.current_user.id
        )
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    extraction = await get_financial_extraction(document_id)
    if not extraction or extraction.get("status") != "completed":
        raise HTTPException(
            status_code=409,
            detail="A completed financial extraction is required before downloading.",
        )

    filename_stem = Path(document.get("filename") or "financial-report").stem
    safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", filename_stem).strip("_") or "financial-report"

    payload = {
        "document_id": document_id,
        "filename": document.get("filename"),
        "status": extraction.get("status"),
        "extracted_at": extraction.get("extracted_at"),
        "result": extraction.get("result") or {},
    }

    if format == "json":
        return JSONResponse(
            content=payload,
            headers={
                "Content-Disposition": f'attachment; filename="{safe_stem}_financial_analysis.json"'
            },
        )

    pdf_bytes = _build_simple_pdf(
        _financial_report_lines(document.get("filename") or safe_stem, extraction)
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_stem}_financial_analysis.pdf"'
        },
    )


# GET RED FLAG ANALYSIS
# ============================================================

@router.get("/{document_id}/red-flags")
async def get_document_red_flags(document_id: str, request: Request):
    """Retrieve detected risks and explainable filtered mentions."""
    try:
        document = await get_document_by_id_for_owner(
            document_id, request.state.current_user.id
        )
        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found",
            )

        analysis = await get_red_flag_analysis(document_id)
        if not analysis:
            return {
                "document_id": document_id,
                "filename": document["filename"],
                "status": "pending",
                "summary": {
                    "total_findings": 0, "detected_findings": 0,
                    "filtered_mentions": 0,
                    "critical": 0, "high": 0, "medium": 0, "low": 0,
                },
                "findings": [],
                "filtered_mentions": [],
                "message": "Red Flag analysis has not completed yet.",
            }

        stored = analysis.get("findings", [])
        if not isinstance(stored, list):
            stored = []
        # Backward compatibility: historical records have no status and are
        # interpreted as detected findings, exactly as before this update.
        findings = [x for x in stored if isinstance(x, dict) and x.get("status") != "filtered"]
        filtered_mentions = [x for x in stored if isinstance(x, dict) and x.get("status") == "filtered"]
        severity_counts = {key: 0 for key in ("critical", "high", "medium", "low")}
        for finding in findings:
            severity = str(finding.get("severity", "low")).strip().lower()
            if severity in severity_counts:
                severity_counts[severity] += 1

        summary = {
            "total_findings": len(findings),
            "detected_findings": len(findings),
            "filtered_mentions": len(filtered_mentions),
            **severity_counts,
        }
        return {
            "document_id": document_id,
            "filename": document["filename"],
            "status": analysis.get("status", "unknown"),
            "error": analysis.get("error"),
            "analyzed_at": analysis.get("analyzed_at"),
            "summary": summary,
            "findings": findings,
            "filtered_mentions": filtered_mentions,
            "message": "Red Flag analysis completed.",
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("[red-flags] Failed to retrieve analysis")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve Red Flag analysis.",
        )


# ============================================================
# COMPREHENSIVE REPORT AGENT
# ============================================================

@router.get("/{document_id}/report")
async def get_comprehensive_report(
    document_id: str,
    request: Request,
    comparison_document_ids: list[str] = Query(default=[]),
    comparison_mode: str = Query(default="company", pattern="^(company|year)$"),
):
    """Generate a comprehensive report from saved agent outputs."""

    try:
        document = await get_document_by_id_for_owner(
            document_id, request.state.current_user.id
        )

        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found.",
            )

        extraction = await get_financial_extraction(document_id)

        if not extraction:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A completed financial extraction is required before generating the report.",
            )

        extraction_status = str(
            extraction.get("status", "")
        ).strip().lower()

        if extraction_status and extraction_status not in {
            "completed", "complete", "success", "succeeded"
        }:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Financial extraction is not completed yet.",
            )

        red_flags = await get_red_flag_analysis(document_id)

        selected_ids = list(dict.fromkeys(
            [document_id] + [
                str(item).strip()
                for item in comparison_document_ids
                if str(item).strip()
            ]
        ))

        comparison = None
        if len(selected_ids) >= 2:
            comparison_body = CompareDocumentsBody(
                document_ids=selected_ids,
                comparison_mode=comparison_mode,
            )
            comparison = await compare_financial_documents(
                comparison_body, request
            )

        report = build_comprehensive_report(
            document=document,
            extraction=extraction,
            red_flag_analysis=red_flags,
            company_comparison=comparison,
        )

        return JSONResponse(content=report)

    except HTTPException:
        raise

    except Exception:
        logger.exception("[report-agent] Report generation failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate comprehensive financial report.",
        )


@router.get("/{document_id}/report/download")
async def download_comprehensive_report(
    document_id: str,
    request: Request,
    format: str = Query(default="pdf", pattern="^(pdf|json)$"),
    comparison_document_ids: list[str] = Query(default=[]),
):
    """Download the comprehensive Report Agent output as PDF or JSON."""

    try:
        document = await get_document_by_id_for_owner(
            document_id, request.state.current_user.id
        )

        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found.",
            )

        extraction = await get_financial_extraction(document_id)

        if not extraction:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A completed financial extraction is required before downloading.",
            )

        extraction_status = str(
            extraction.get("status", "")
        ).strip().lower()

        if extraction_status and extraction_status not in {
            "completed", "complete", "success", "succeeded"
        }:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Financial extraction is not completed yet.",
            )

        red_flags = await get_red_flag_analysis(document_id)
        comparison = await _report_comparison_for_owner(
            document_id,
            comparison_document_ids,
            request.state.current_user.id,
        )

        report = build_comprehensive_report(
            document=document,
            extraction=extraction,
            red_flag_analysis=red_flags,
            company_comparison=comparison,
        )

        filename = Path(
            document.get("filename") or "financial-report"
        ).stem

        safe_stem = (
            re.sub(r"[^A-Za-z0-9_-]+", "_", filename).strip("_")
            or "financial-report"
        )

        if format == "json":
            return JSONResponse(
                content=report,
                headers={
                    "Content-Disposition":
                        f'attachment; filename="{safe_stem}_comprehensive_report.json"'
                },
            )

        pdf_bytes = build_report_pdf(report)

        # Embed the Comparison Agent PDF when a comparison is available.
        if comparison:
            comparison_pdf = build_comparison_report_pdf(comparison)

            if comparison_pdf and comparison_pdf.startswith(b"%PDF"):
                main_reader = PdfReader(BytesIO(pdf_bytes))
                writer = PdfWriter()
                writer.append(main_reader)

                from pypdf.generic import NameObject, TextStringObject, DictionaryObject

                attachment_name = f"{safe_stem}_comparison_report.pdf"
                # Append the actual Comparison Agent PDF pages.
                comparison_reader = PdfReader(BytesIO(comparison_pdf))
                comparison_start_page = len(writer.pages)
                writer.append(comparison_reader)

                # Link the visible card button to the first comparison page.
                card_position = report.get("_comparison_card_position")
                if card_position:
                    card_page_index, button_rect = card_position

                    if (
                        0 <= card_page_index < comparison_start_page
                        and comparison_start_page < len(writer.pages)
                    ):
                        writer.add_annotation(
                            card_page_index,
                            {
                                "/Type": "/Annot",
                                "/Subtype": "/Link",
                                "/Rect": button_rect,
                                "/Border": [0, 0, 0],
                                "/Contents": "Open Comparison Agent Report",
                                "/A": {
                                    "/S": "/GoTo",
                                    "/D": [
                                        writer.pages[comparison_start_page].indirect_reference,
                                        "/Fit",
                                    ],
                                },
                            },
                        )

                output = BytesIO()
                writer.write(output)
                pdf_bytes = output.getvalue()

        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition":
                    f'attachment; filename="{safe_stem}_comprehensive_report.pdf"'
            },
        )

    except HTTPException:
        raise

    except Exception:
        logger.exception("[report-agent] Report download failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate comprehensive report download.",
        )


# ============================================================
# DELETE DOCUMENT
# ============================================================

@router.delete("/{document_id}")
async def delete_document_endpoint(document_id: str, request: Request):
    """Delete a document and its database record."""

    try:
        document = await get_document_by_id_for_owner(
            document_id, request.state.current_user.id
        )

        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Document not found: {document_id}",
            )

        db_success = await delete_document_for_owner(
            document_id, request.state.current_user.id
        )

        if not db_success:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to delete document from database",
            )

        file_path = Path(document["file_path"])

        if file_path.exists():
            delete_file(file_path)

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "success",
                "message": f"Document deleted: {document['filename']}",
            },
        )

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception("[documents] Failed to delete document")

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete document: {str(exc)}",
        )