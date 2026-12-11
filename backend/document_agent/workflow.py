
"""
LangGraph orchestration for the FinSight multi-agent document workflow.

Coordinates the existing Document, Financial Extraction and Red Flag
agents sequentially without replacing their implementations.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from backend.database.db import (
    update_document_status,
    save_financial_extraction,
)
from backend.document_agent.pipeline import process_document
from backend.extraction_agent import extract_financials
from backend.red_flag_agent.agent import run_red_flag_agent

logger = logging.getLogger(__name__)


class DocumentWorkflowState(TypedDict, total=False):
    file_path: str
    document_id: str
    filename: str

    indexing_success: bool
    indexing_result: dict[str, Any]
    extraction_result: dict[str, Any]
    red_flag_result: dict[str, Any]

    indexing_status: str
    extraction_status: str
    red_flag_status: str
    workflow_status: str

    errors: list[str]


# ============================================================
# 1. DOCUMENT AGENT
# ============================================================

async def index_document(state: DocumentWorkflowState):
    """Extract, clean, chunk, embed and index the uploaded document."""

    document_id = state["document_id"]

    try:
        await update_document_status(document_id, "processing")

        result = await asyncio.to_thread(
            process_document,
            file_path=state["file_path"],
            document_id=document_id,
            metadata={},
        )

        result_data = {
            "success": result.success,
            "document_id": result.document_id,
            "pages_extracted": result.pages_extracted,
            "chunks_generated": result.chunks_generated,
            "chunks_indexed": result.chunks_indexed,
            "message": result.message,
            "error": result.error,
        }

        if not result.success:
            await update_document_status(document_id, "failed")

            error = str(result.error or "Document indexing failed.")

            return {
                "indexing_success": False,
                "indexing_result": result_data,
                "indexing_status": "failed",
                "extraction_status": "skipped",
                "red_flag_status": "skipped",
                "workflow_status": "indexing_failed",
                "errors": [error],
            }

        await update_document_status(document_id, "indexed")

        logger.info(
            "[workflow] Document indexed: %s (%s chunks)",
            state["filename"],
            result.chunks_indexed,
        )

        return {
            "indexing_success": True,
            "indexing_result": result_data,
            "indexing_status": "completed",
            "extraction_status": "pending",
            "red_flag_status": "pending",
            "workflow_status": "indexing_completed",
        }

    except Exception as exc:
        logger.exception(
            "[workflow] Document indexing failed for %s",
            document_id,
        )

        await update_document_status(document_id, "failed")

        return {
            "indexing_success": False,
            "indexing_status": "failed",
            "extraction_status": "skipped",
            "red_flag_status": "skipped",
            "workflow_status": "indexing_failed",
            "errors": [str(exc)],
        }


# ============================================================
# 2. FINANCIAL EXTRACTION AGENT
# ============================================================

async def extract_financial_data(state: DocumentWorkflowState):
    """Run and persist the existing Financial Extraction Agent."""

    document_id = state["document_id"]

    try:
        result = await asyncio.to_thread(
            extract_financials,
            state["file_path"],
            document_id,
        )

        result_data = result.to_dict()

        saved = await save_financial_extraction(
            document_id=document_id,
            result=result_data,
            status="completed",
        )

        if not saved:
            error = (
                "Financial extraction completed, "
                "but its result could not be saved."
            )

            logger.error(
                "[workflow] %s Document: %s",
                error,
                document_id,
            )

            errors = list(state.get("errors", []))
            errors.append(error)

            return {
                "extraction_result": result_data,
                "extraction_status": "failed",
                "errors": errors,
            }

        logger.info(
            "[workflow] Financial extraction completed for %s",
            state["filename"],
        )

        return {
            "extraction_result": result_data,
            "extraction_status": "completed",
        }

    except Exception as exc:
        logger.exception(
            "[workflow] Financial extraction failed for %s",
            document_id,
        )

        failure_result = {
            "status": "failed",
            "error": str(exc),
        }

        saved = await save_financial_extraction(
            document_id=document_id,
            result=failure_result,
            status="failed",
            error=str(exc),
        )

        if not saved:
            logger.error(
                "[workflow] Could not persist extraction failure for %s",
                document_id,
            )

        errors = list(state.get("errors", []))
        errors.append(f"Financial Extraction: {exc}")

        return {
            "extraction_result": failure_result,
            "extraction_status": "failed",
            "errors": errors,
        }


# ============================================================
# 3. RED FLAG AGENT
# ============================================================

async def analyze_red_flags(state: DocumentWorkflowState):
    """Run the existing Red Flag Agent."""

    document_id = state["document_id"]

    try:
        result = await run_red_flag_agent(
            file_path=state["file_path"],
            document_id=document_id,
            filename=state["filename"],
            financial_data=state.get("extraction_result"),
        )

        if isinstance(result, dict):
            result_data = result
            agent_status = (
                "failed"
                if str(result.get("status", "")).lower() == "failed"
                else "completed"
            )
        else:
            result_data = {
                "status": "completed",
                "result": result,
            }
            agent_status = "completed"

        logger.info(
            "[workflow] Red Flag Agent %s for %s",
            agent_status,
            state["filename"],
        )

        if agent_status == "failed":
            errors = list(state.get("errors", []))
            errors.append(
                str(result_data.get("error", "Red Flag analysis failed."))
            )

            return {
                "red_flag_result": result_data,
                "red_flag_status": "failed",
                "errors": errors,
            }

        return {
            "red_flag_result": result_data,
            "red_flag_status": "completed",
        }

    except Exception as exc:
        logger.exception(
            "[workflow] Red Flag analysis failed for %s",
            document_id,
        )

        errors = list(state.get("errors", []))
        errors.append(f"Red Flag Analysis: {exc}")

        return {
            "red_flag_result": {
                "status": "failed",
                "error": str(exc),
            },
            "red_flag_status": "failed",
            "errors": errors,
        }


# ============================================================
# WORKFLOW ROUTING
# ============================================================

def route_after_indexing(state: DocumentWorkflowState):
    """Continue only if document indexing succeeded."""

    if state.get("indexing_success"):
        return "extract"

    return END


# ============================================================
# BUILD LANGGRAPH WORKFLOW
# ============================================================

def build_document_workflow():
    """Build and compile the sequential multi-agent workflow."""

    graph = StateGraph(DocumentWorkflowState)

    graph.add_node("index", index_document)
    graph.add_node("extract", extract_financial_data)
    graph.add_node("red_flags", analyze_red_flags)

    graph.add_edge(START, "index")

    graph.add_conditional_edges(
        "index",
        route_after_indexing,
        {
            "extract": "extract",
            END: END,
        },
    )

    graph.add_edge("extract", "red_flags")
    graph.add_edge("red_flags", END)

    return graph.compile()


document_workflow = build_document_workflow()


# ============================================================
# EXECUTE COMPLETE WORKFLOW
# ============================================================

async def run_document_workflow(
    file_path: str,
    document_id: str,
    filename: str,
):
    """Execute all agents sequentially and return consolidated results."""

    initial_state: DocumentWorkflowState = {
        "file_path": file_path,
        "document_id": document_id,
        "filename": filename,
        "indexing_success": False,
        "indexing_status": "pending",
        "extraction_status": "pending",
        "red_flag_status": "pending",
        "workflow_status": "started",
        "errors": [],
    }

    final_state = await document_workflow.ainvoke(initial_state)

    if final_state.get("indexing_status") == "failed":
        workflow_status = "indexing_failed"

    elif (
        final_state.get("extraction_status") == "failed"
        or final_state.get("red_flag_status") == "failed"
    ):
        workflow_status = "completed_with_errors"

    else:
        workflow_status = "completed"

    final_state["workflow_status"] = workflow_status

    logger.info(
        "[workflow] Finished document=%s, status=%s, "
        "indexing=%s, extraction=%s, red_flags=%s",
        document_id,
        workflow_status,
        final_state.get("indexing_status"),
        final_state.get("extraction_status"),
        final_state.get("red_flag_status"),
    )

    return final_state
