"""Chat API routes for query execution."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
import uuid
from datetime import datetime

from app.api.deps import get_main_loop, get_db
from app.api.schemas import (
    QueryRequest,
    QueryResponse,
    QueryMetricsResponse,
    RoundMetricsResponse,
    StepResponse,
    SessionResponse,
    SessionListResponse,
    CreateSessionRequest,
    MessageResponse,
)
from app.storage.database import Database
from app.storage.session_store import SessionStore
from app.models.session import Session, Message

router = APIRouter(prefix="/chat", tags=["chat"])


def get_session_store(db: Database = Depends(get_db)) -> SessionStore:
    """Get session store dependency."""
    return SessionStore(db)


def _build_session_response(session: Session) -> SessionResponse:
    """Convert a Session model to SessionResponse."""
    return SessionResponse(
        id=session.id,
        title=session.title,
        document_ids=session.document_ids,
        messages=[
            MessageResponse(
                id=m.id,
                role=m.role,
                content=m.content,
                quality_score=m.quality_score,
                source_nodes=m.source_nodes,
                created_at=m.created_at,
            )
            for m in session.messages
        ],
        created_at=session.created_at,
        updated_at=session.updated_at,
        is_active=session.is_active,
    )


def _build_query_response(arks_response) -> QueryResponse:
    """Convert ARKS QueryResponse to API QueryResponse."""
    steps = []
    for step in arks_response.steps:
        steps.append(
            StepResponse(
                type=step.type,
                input=step.input,
                output=step.output,
                level=step.level.name if step.level else None,
                latency_ms=step.latency_ms,
            )
        )

    metrics = None
    if arks_response.metrics:
        m = arks_response.metrics
        metrics = QueryMetricsResponse(
            trace_id=m.trace_id,
            total_attempts=m.total_attempts,
            total_cost=m.total_cost,
            total_latency_ms=m.total_latency_ms,
            remaining_budget=m.remaining_budget,
            rewrite_count=m.rewrite_count,
            upgrade_count=m.upgrade_count,
            retry_count=m.retry_count,
            cache_hit=m.cache_hit,
            first_round_hit=m.first_round_hit,
            no_results=m.no_results,
            llm_cost=m.llm_cost,
            prompt_tokens=m.prompt_tokens,
            completion_tokens=m.completion_tokens,
            total_tokens=m.total_tokens,
            rounds=[
                RoundMetricsResponse(
                    attempt=r.attempt,
                    query=r.query,
                    level=f"L{r.level.value}",
                    strategies=r.strategies,
                    decomposed_queries=r.decomposed_queries,
                    expanded_queries=r.expanded_queries,
                    results=r.results,
                    valid_results=r.valid_results,
                    selected_score=r.selected_score,
                    round_cost=r.round_cost,
                    round_latency_ms=r.round_latency_ms,
                    decision=r.decision,
                    reason=r.reason,
                )
                for r in m.rounds
            ],
        )

    return QueryResponse(
        answer=arks_response.answer,
        quality_score=arks_response.quality_score,
        level=arks_response.level.name,
        issues=list(arks_response.issues),
        steps=steps,
        terminated_reason=arks_response.terminated_reason,
        from_cache=arks_response.from_cache,
        metrics=metrics,
        source_nodes=[],  # Would extract from response if available
        source_files=[],
    )


@router.post("/query", response_model=QueryResponse)
async def query(
    request: QueryRequest,
):
    """
    Execute a query against the knowledge base.

    Returns the answer with quality metrics and execution trace.
    """
    main_loop = get_main_loop()

    # Execute query through MainLoop
    response = await main_loop.run(request.query)

    return _build_query_response(response)


@router.get("/sessions", response_model=SessionListResponse)
async def list_sessions(
    limit: int = 100,
    offset: int = 0,
    store: SessionStore = Depends(get_session_store),
):
    """List all chat sessions."""
    sessions = store.list_sessions(limit=limit, offset=offset)
    return SessionListResponse(
        sessions=[_build_session_response(s) for s in sessions],
        total=len(sessions),
    )


@router.post("/sessions", response_model=SessionResponse)
async def create_session(
    request: CreateSessionRequest,
    store: SessionStore = Depends(get_session_store),
):
    """Create a new chat session."""
    session = Session(
        id=str(uuid.uuid4()),
        title=request.title or "New Session",
        document_ids=request.document_ids or [],
        created_at=datetime.now(),
        updated_at=datetime.now(),
        is_active=True,
    )
    created = store.create_session(session)
    return _build_session_response(created)


@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session(
    session_id: str,
    store: SessionStore = Depends(get_session_store),
):
    """Get a session with its messages."""
    session = store.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return _build_session_response(session)


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    store: SessionStore = Depends(get_session_store),
):
    """Delete a session and its messages."""
    success = store.delete_session(session_id)
    if not success:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"deleted": True}


@router.post("/sessions/{session_id}/messages")
async def add_message(
    session_id: str,
    role: str,
    content: str,
    quality_score: Optional[float] = None,
    source_nodes: Optional[list[str]] = None,
    store: SessionStore = Depends(get_session_store),
):
    """Add a message to a session."""
    session = store.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    message = Message(
        id=str(uuid.uuid4()),
        role=role,
        content=content,
        quality_score=quality_score,
        source_nodes=source_nodes or [],
        created_at=datetime.now(),
    )
    store.add_message(session_id, message)
    return {"id": message.id}


@router.get("/debug-config")
async def debug_config():
    """Debug endpoint to verify current model configuration."""
    from app.api.deps import get_arks_config

    config = get_arks_config()
    return {
        "status": "ok",
        "router_model": config.router_model.model_name,
        "router_api_base": config.router_model.api_base,
        "executor_model": config.executor_model.model_name,
        "executor_api_base": config.executor_model.api_base,
        "evaluator_model": config.evaluator_model.model_name,
        "evaluator_api_base": config.evaluator_model.api_base,
    }
