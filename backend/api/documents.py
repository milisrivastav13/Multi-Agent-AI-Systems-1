
"""
Documents API Endpoints
Handles document upload, listing, retrieval, deletion,
document indexing, financial extraction, and Red Flag analysis.
"""

import asyncio
import logging
from pathlib import Path
from typing import Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    UploadFile,
    File,
    HTTPException,
    Query,
    status,
)
from fastapi.responses import JSONResponse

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
)

from backend.document_agent.workflow import run_document_workflow
from backend.extraction_agent import extract_financials
from backend.comparison_agent.models import ComparisonRequest
from backend.comparison_agent.agent import (
    ComparisonDatabaseError,
    ComparisonNotFoundError,
    ComparisonUnavailableError,
    ComparisonValidationError,
    compare_documents,
)


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/documents",
    tags=["documents"],
)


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
        any_filter = (
            status_filter is not None
            or file_type is not None
            or search is not None
        )

        if any_filter:
            documents = await get_documents_filtered(
                status=status_filter,
                file_type=file_type,
                search=search,
            )
        else:
            documents = await get_all_documents()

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
async def get_document(document_id: str):
    """Retrieve a specific document by its ID."""

    try:
        document = await get_document_by_id(document_id)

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
async def run_document_financials(document_id: str):
    """
    Run Financial Extraction Agent for an already indexed document.
    Does not repeat indexing or execute the Red Flag Agent.
    """

    try:
        document = await get_document_by_id(document_id)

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

@router.post("/compare")
async def compare_financial_documents(request: ComparisonRequest):
    """Compare financial extraction results for two or more documents."""

    try:
        result = await compare_documents(request)
        return result.to_dict()
    except ComparisonNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except ComparisonUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
    except ComparisonDatabaseError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except ComparisonValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception:
        logger.exception("[comparison] Unexpected comparison failure")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Financial comparison could not be completed.",
        )


@router.get("/{document_id}/financials")
async def get_document_financials(document_id: str):
    """Retrieve persisted financial metrics for an uploaded document."""

    try:
        document = await get_document_by_id(document_id)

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
# GET RED FLAG ANALYSIS
# ============================================================

@router.get("/{document_id}/red-flags")
async def get_document_red_flags(document_id: str):
    """Retrieve Red Flag Agent findings and calculate severity summary."""

    try:
        document = await get_document_by_id(document_id)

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
                    "total_findings": 0,
                    "critical": 0,
                    "high": 0,
                    "medium": 0,
                    "low": 0,
                },
                "findings": [],
                "message": "Red Flag analysis has not completed yet.",
            }

        findings = analysis.get("findings", [])

        if not isinstance(findings, list):
            findings = []

        severity_counts = {
            "critical": 0,
            "high": 0,
            "medium": 0,
            "low": 0,
        }

        for finding in findings:
            if not isinstance(finding, dict):
                continue

            severity = str(
                finding.get("severity", "low")
            ).strip().lower()

            if severity in severity_counts:
                severity_counts[severity] += 1

        summary = {
            "total_findings": len(findings),
            **severity_counts,
        }

        return {
            "document_id": document_id,
            "filename": document["filename"],
            **analysis,
            "summary": summary,
            "findings": findings,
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
# DELETE DOCUMENT
# ============================================================

@router.delete("/{document_id}")
async def delete_document_endpoint(document_id: str):
    """Delete a document and its database record."""

    try:
        document = await get_document_by_id(document_id)

        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Document not found: {document_id}",
            )

        db_success = await db_delete_document(document_id)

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
