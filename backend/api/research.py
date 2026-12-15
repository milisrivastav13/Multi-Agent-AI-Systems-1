"""
Authenticated Research Agent API.

Every retrieval request is restricted to documents owned by the
authenticated user. A requested document must also belong to that user.
"""

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend.database.db import (
    get_document_by_id_for_owner,
    get_documents_for_owner,
)
from backend.research_agent import build_retriever, run_research_query
from backend.document_agent.exceptions import DocumentAgentError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research", tags=["research-agent"])


class ResearchQueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    document_id: Optional[str] = Field(
        default=None,
        description="Optional document ID owned by the authenticated user.",
    )
    top_k: int = Field(default=5, ge=1, le=20)


@router.post("/query")
async def research_query(body: ResearchQueryRequest, request: Request):
    """Run evidence-based research within the current user's document scope."""

    if not body.query.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Query must not be empty.",
        )

    current_user = getattr(request.state, "current_user", None)
    if current_user is None or getattr(current_user, "id", None) is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )

    owner_id = current_user.id

    try:
        owned_documents = await get_documents_for_owner(owner_id)
        allowed_document_ids = [
            str(item["document_id"])
            for item in owned_documents
            if item.get("document_id") is not None
        ]

        if body.document_id is not None:
            requested_document = await get_document_by_id_for_owner(
                body.document_id,
                owner_id,
            )
            if requested_document is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Document not found.",
                )

            # Use the exact validated ID, not an untrusted request value.
            allowed_document_ids = [
                str(requested_document["document_id"])
            ]

        retriever = build_retriever(
            top_k=body.top_k,
            allowed_document_ids=allowed_document_ids,
        )

        result = await asyncio.to_thread(
            run_research_query,
            body.query,
            body.document_id,
            retriever,
        )

    except HTTPException:
        raise
    except DocumentAgentError as exc:
        logger.warning("[research-api] DocumentAgentError: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The document retrieval service is temporarily unavailable.",
        )
    except Exception:
        logger.exception("[research-api] Unexpected error")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred during the research query.",
        )

    response_data = result.to_dict()
    response_data["chunk_count"] = sum(
        len(item.get("chunks", []))
        for item in response_data.get("sub_results", [])
    )

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=response_data,
    )
