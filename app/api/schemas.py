"""Pydantic schemas for ARKS API."""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class QueryLevel(str, Enum):
    """Query complexity/strategy level."""

    L1 = "L1"
    L2 = "L2"
    L3 = "L3"


# --- Query/Chat Schemas ---


class QueryRequest(BaseModel):
    """Request body for querying the knowledge base."""

    query: str = Field(..., min_length=1, max_length=5000)
    session_id: Optional[str] = None
    document_ids: Optional[List[str]] = None
    preferred_level: Optional[QueryLevel] = None
    use_cache: bool = True


class StepResponse(BaseModel):
    """A single step in the execution trace."""

    type: str
    input: Dict[str, Any]
    output: Dict[str, Any]
    level: Optional[str] = None
    latency_ms: float = 0.0


class RoundMetricsResponse(BaseModel):
    """Per-round execution metrics."""

    attempt: int
    query: str
    level: str
    strategies: List[str]
    decomposed_queries: int
    expanded_queries: int
    results: int
    valid_results: int
    selected_score: float
    round_cost: float
    round_latency_ms: float
    decision: str
    reason: str


class QueryMetricsResponse(BaseModel):
    """Aggregated metrics for a full query execution."""

    trace_id: str
    total_attempts: int = 0
    total_cost: float = 0.0
    total_latency_ms: float = 0.0
    remaining_budget: float = 0.0
    rewrite_count: int = 0
    upgrade_count: int = 0
    retry_count: int = 0
    cache_hit: bool = False
    first_round_hit: bool = False
    no_results: bool = False
    llm_cost: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    rounds: List[RoundMetricsResponse] = []


class QueryResponse(BaseModel):
    """Response from a query execution."""

    answer: str
    quality_score: float
    level: QueryLevel
    issues: List[str] = []
    steps: List[StepResponse] = []
    terminated_reason: str
    from_cache: bool = False
    metrics: Optional[QueryMetricsResponse] = None
    source_nodes: List[str] = []
    source_files: List[str] = []


# --- Session Schemas ---


class MessageResponse(BaseModel):
    """A message in a conversation."""

    id: str
    role: str  # "user" | "assistant" | "system"
    content: str
    quality_score: Optional[float] = None
    source_nodes: List[str] = []
    created_at: datetime


class SessionResponse(BaseModel):
    """A conversation session."""

    id: str
    title: str
    document_ids: List[str] = []
    messages: List[MessageResponse] = []
    created_at: datetime
    updated_at: datetime
    is_active: bool


class SessionListResponse(BaseModel):
    """List of sessions."""

    sessions: List[SessionResponse]
    total: int


class CreateSessionRequest(BaseModel):
    """Request to create a new session."""

    title: Optional[str] = "New Session"
    document_ids: Optional[List[str]] = None


# --- Document Schemas ---


class DocumentFormat(str, Enum):
    PDF = "pdf"
    EPUB = "epub"
    MOBI = "mobi"
    TXT = "txt"


class DocumentStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    INDEXED = "indexed"
    FAILED = "failed"


class DocumentResponse(BaseModel):
    """A document in the knowledge base."""

    id: str
    title: str
    author: Optional[str] = None
    format: DocumentFormat
    file_path: str
    status: DocumentStatus
    node_count: int = 0
    total_chars: int = 0
    metadata: Dict[str, Any] = {}
    created_at: datetime
    updated_at: datetime
    error_message: Optional[str] = None


class DocumentListResponse(BaseModel):
    """List of documents."""

    documents: List[DocumentResponse]
    total: int


class DocumentUploadResponse(BaseModel):
    """Response from document upload."""

    document: DocumentResponse
    nodes_created: int = 0


# --- MindMap Schemas ---


class MindMapStatus(str, Enum):
    PENDING = "pending"
    GENERATING = "generating"
    COMPLETED = "completed"
    FAILED = "failed"


class MindMapNodeResponse(BaseModel):
    """A node in a mind map."""

    id: str
    text: str
    children: List["MindMapNodeResponse"] = []
    metadata: Dict[str, Any] = {}


class MindMapResponse(BaseModel):
    """A mind map for a document."""

    id: str
    document_id: str
    title: str
    status: MindMapStatus
    data: MindMapNodeResponse
    generated_at: datetime
    metadata: Dict[str, Any] = {}


# --- Health ---


class HealthResponse(BaseModel):
    """Health check response."""

    status: str = "healthy"
    version: str = "0.1.0"
