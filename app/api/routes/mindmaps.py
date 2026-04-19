"""MindMap API routes."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_db, get_index_store
from app.api.schemas import (
    MindMapResponse,
    MindMapNodeResponse,
)
from app.storage.database import Database
from app.storage.mindmap_store import MindMapStore
from app.services.mindmap_service import MindMapService
from app.models.mindmap import MindMap, MindMapNode

router = APIRouter(prefix="/mindmaps", tags=["mindmaps"])


def get_mindmap_store(db: Database = Depends(get_db)) -> MindMapStore:
    """Get mindmap store dependency."""
    return MindMapStore(db)


def get_mindmap_service(
    db: Database = Depends(get_db),
    index_store=Depends(get_index_store),
) -> MindMapService:
    """Get mindmap service dependency."""
    return MindMapService(db=db, index_store=index_store._store)


def _build_mindmap_node_response(node: MindMapNode) -> MindMapNodeResponse:
    """Convert a MindMapNode to MindMapNodeResponse."""
    return MindMapNodeResponse(
        id=node.id,
        text=node.text,
        children=[_build_mindmap_node_response(c) for c in node.children],
        metadata=node.metadata,
    )


def _build_mindmap_response(mindmap: MindMap) -> MindMapResponse:
    """Convert a MindMap to MindMapResponse."""
    from app.api.schemas import MindMapStatus as SchemaMindMapStatus

    return MindMapResponse(
        id=mindmap.id,
        document_id=mindmap.document_id,
        title=mindmap.title,
        status=SchemaMindMapStatus(mindmap.status.value),
        data=_build_mindmap_node_response(mindmap.root)
        if mindmap.root
        else MindMapNodeResponse(id="", text=""),
        generated_at=mindmap.generated_at,
        metadata=mindmap.metadata,
    )


@router.get("/document/{document_id}", response_model=MindMapResponse)
async def get_mindmap_for_document(
    document_id: str,
    service: MindMapService = Depends(get_mindmap_service),
):
    """Get the mind map for a document."""
    mindmap = service.get_mindmap_for_document(document_id)
    if not mindmap:
        raise HTTPException(status_code=404, detail="Mind map not found")
    return _build_mindmap_response(mindmap)


@router.post("/document/{document_id}/generate", response_model=MindMapResponse)
async def generate_mindmap(
    document_id: str,
    title: Optional[str] = None,
    max_depth: int = 4,
    max_nodes_per_level: int = 20,
    min_node_content_chars: int = 50,
    service: MindMapService = Depends(get_mindmap_service),
):
    """Generate a mind map from a document."""
    try:
        mindmap = service.generate(
            document_id=document_id,
            title=title,
            max_depth=max_depth,
            max_nodes_per_level=max_nodes_per_level,
            min_node_content_chars=min_node_content_chars,
        )
        return _build_mindmap_response(mindmap)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{mindmap_id}", response_model=MindMapResponse)
async def get_mindmap(
    mindmap_id: str,
    service: MindMapService = Depends(get_mindmap_service),
):
    """Get a mind map by ID."""
    mindmap = service.get_mindmap(mindmap_id)
    if not mindmap:
        raise HTTPException(status_code=404, detail="Mind map not found")
    return _build_mindmap_response(mindmap)


@router.delete("/{mindmap_id}")
async def delete_mindmap(
    mindmap_id: str,
    store: MindMapStore = Depends(get_mindmap_store),
):
    """Delete a mind map."""
    success = store.delete(mindmap_id)
    if not success:
        raise HTTPException(status_code=404, detail="Mind map not found")
    return {"deleted": True}


@router.get("/document/{document_id}/mermaid")
async def get_mindmap_mermaid(
    document_id: str,
    service: MindMapService = Depends(get_mindmap_service),
):
    """Get the mind map for a document as Mermaid.js code."""
    mindmap = service.get_mindmap_for_document(document_id)
    if not mindmap:
        raise HTTPException(status_code=404, detail="Mind map not found")
    mermaid_code = service.to_mermaid(mindmap)
    return {"mermaid": mermaid_code}


@router.get("/document/{document_id}/outline")
async def get_mindmap_outline(
    document_id: str,
    service: MindMapService = Depends(get_mindmap_service),
):
    """Get the mind map for a document as markdown outline."""
    mindmap = service.get_mindmap_for_document(document_id)
    if not mindmap:
        raise HTTPException(status_code=404, detail="Mind map not found")
    outline = service.to_outline(mindmap)
    return {"outline": outline}
