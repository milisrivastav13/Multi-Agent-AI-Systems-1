"""
Research Agent API endpoint.

POST /api/research/query

Accepts a user query (and optional document_id), runs it through
the Research Agent (query splitting, retrieval and evidence-based synthesis), and
returns a structured JSON response.

The endpoint returns deterministic evidence-based synthesis and
source metadata. Retrieval errors are isolated per sub-question.
"""

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend.research_agent import build_retriever, run_research_query
from backend.document_agent.exceptions import DocumentAgentError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research", tags=["research-agent"])


# ---------------------------------------------------------------------------
# Request model
# ---------------------------------------------------------------------------

class ResearchQueryRequest(BaseModel):
    query: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="The research question. May be a compound query.",
    )
    document_id: Optional[str] = Field(
        default=None,
        description="Restrict retrieval to a single document. Omit to search all indexed documents.",
    )
    top_k: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Maximum chunks to retrieve per sub-question.",
    )


# ---------------------------------------------------------------------------
# POST /api/research/query
# ---------------------------------------------------------------------------

@router.post("/query")
async def research_query(body: ResearchQueryRequest):
    """
    Execute a research query against indexed documents.

    Workflow:
      1. Validate the query string.
      2. Split compound queries into sub-questions.
      3. Retrieve relevant chunks for each sub-question.
      4. Synthesize an evidence-based answer with citations.
      5. Return structured results.

    final_answer contains deterministic evidence-based synthesis; no external LLM is required.
    Retrieved chunks and their source metadata are always included.
    """
    logger.info("[research-api] query=%r doc=%s top_k=%d",
                body.query, body.document_id, body.top_k)

    if not body.query.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Query must not be empty.",
        )

    try:
        retriever = build_retriever(top_k=body.top_k)

        # run_research_query is synchronous (regex + sync search_documents
        # under asyncio.to_thread).  Run it in a worker thread.
        result = await asyncio.to_thread(
            run_research_query,
            body.query,
            body.document_id,
            retriever,
        )

    except DocumentAgentError as exc:
        logger.warning("[research-api] DocumentAgentError: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Retrieval service error: {exc}",
        )
    except Exception:
        logger.exception("[research-api] Unexpected error")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred during the research query.",
        )

    # Serialise and add a convenience chunk_count summary.
    response_data = result.to_dict()
    response_data["chunk_count"] = sum(
        len(sr["chunks"]) for sr in response_data.get("sub_results", [])
    )

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=response_data,
    )
