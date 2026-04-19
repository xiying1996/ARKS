"""Document API routes for upload and management."""

import os
import shutil
import tempfile
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.api.deps import get_db, get_index_store
from app.api.schemas import (
    DocumentResponse,
    DocumentListResponse,
    DocumentUploadResponse,
)
from app.storage.database import Database
from app.storage.document_store import DocumentStore
from app.services.document_service import DocumentService
from app.models.document import Document, DocumentFormat as DocFormat, DocumentStatus as DocStatus
from app_config import config

router = APIRouter(prefix="/documents", tags=["documents"])


def get_document_store(db: Database = Depends(get_db)) -> DocumentStore:
    """Get document store dependency."""
    return DocumentStore(db)


def get_document_service(
    db: Database = Depends(get_db),
    index_store=Depends(get_index_store),
) -> DocumentService:
    """Get document service dependency."""
    return DocumentService(db=db, index_store=index_store._store)


def _build_document_response(doc: Document) -> DocumentResponse:
    """Convert a Document model to DocumentResponse."""
    from app.api.schemas import (
        DocumentFormat as SchemaDocumentFormat,
        DocumentStatus as SchemaDocumentStatus,
    )

    return DocumentResponse(
        id=doc.id,
        title=doc.title,
        author=doc.author,
        format=SchemaDocumentFormat(doc.format.value),
        file_path=doc.file_path,
        status=SchemaDocumentStatus(doc.status.value),
        node_count=doc.node_count,
        total_chars=doc.total_chars,
        metadata=doc.metadata,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        error_message=doc.error_message,
    )


@router.get("/", response_model=DocumentListResponse)
async def list_documents(
    status: Optional[str] = None,
    format: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    store: DocumentStore = Depends(get_document_store),
):
    """List all documents with optional filtering."""
    doc_status = None
    if status:
        try:
            doc_status = DocStatus(status)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid status: {status}")

    doc_format = None
    if format:
        try:
            doc_format = DocFormat(format)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid format: {format}")

    docs = store.list(status=doc_status, format=doc_format, limit=limit, offset=offset)
    return DocumentListResponse(
        documents=[_build_document_response(d) for d in docs],
        total=len(docs),
    )


@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: str,
    store: DocumentStore = Depends(get_document_store),
):
    """Get a document by ID."""
    doc = store.get(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return _build_document_response(doc)


@router.post("/upload", response_model=DocumentUploadResponse)
async def upload_document(
    file: UploadFile = File(...),
    title: Optional[str] = None,
    author: Optional[str] = None,
    service: DocumentService = Depends(get_document_service),
):
    """Upload and import a new document."""
    # Validate file extension
    ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename else ""
    if ext not in config.upload.allowed_extensions:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type: {ext}. Allowed: {', '.join(config.upload.allowed_extensions)}",
        )

    # Check file size (limit to 50MB by default)
    max_size = config.upload.max_file_size_mb * 1024 * 1024
    content = await file.read()
    if len(content) > max_size:
        raise HTTPException(
            status_code=400,
            detail=f"File too large: {len(content) / 1024 / 1024:.1f}MB. Max: {config.upload.max_file_size_mb}MB",
        )

    # Save to temp file first
    suffix = f".{ext}"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    try:
        # Move to documents directory
        doc_id = str(uuid.uuid4())
        filename = f"{doc_id}_{file.filename}"
        dest_path = os.path.join(config.storage.documents_dir, filename)

        # Ensure directory exists
        os.makedirs(config.storage.documents_dir, exist_ok=True)
        shutil.move(tmp_path, dest_path)

        # Import document
        document = service.import_document(
            file_path=dest_path,
            title=title,
            author=author,
        )

        return DocumentUploadResponse(
            document=_build_document_response(document),
            nodes_created=document.node_count,
        )

    except Exception as e:
        # Clean up temp file on error
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    service: DocumentService = Depends(get_document_service),
):
    """Delete a document and its indexed nodes."""
    # Get document to find file path
    doc = service.store.get(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    # Delete file
    if doc.file_path and os.path.exists(doc.file_path):
        try:
            os.remove(doc.file_path)
        except OSError:
            pass  # Ignore file deletion errors

    # Delete from database and index
    success = service.delete_document(document_id)
    if not success:
        raise HTTPException(status_code=404, detail="Document not found")

    return {"deleted": True}
