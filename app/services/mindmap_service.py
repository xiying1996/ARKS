"""Mind map service for generating and managing mind maps"""

from datetime import datetime
from typing import Any, List, Optional

from arks.index.node import Node

from app.models.mindmap import MindMap, MindMapNode, MindMapStatus
from app.storage.database import Database, get_db
from app.storage.mindmap_store import MindMapStore
from app_config import config


class MindMapService:
    """Service for generating and managing mind maps."""

    def __init__(
        self,
        db: Database | None = None,
        index_store: Any | None = None,  # IndexStore interface
    ):
        """
        Initialize mind map service.

        Args:
            db: Database instance
            index_store: Optional index store for fetching nodes
        """
        self.db = db or get_db()
        self.store = MindMapStore(self.db)
        self.index_store = index_store

    def generate(
        self,
        document_id: str,
        title: str | None = None,
        max_depth: int | None = None,
        max_nodes_per_level: int | None = None,
        min_node_content_chars: int | None = None,
    ) -> MindMap:
        """
        Generate a mind map from a document.

        Args:
            document_id: Document ID
            title: Optional title override
            max_depth: Maximum tree depth
            max_nodes_per_level: Max nodes per level
            min_node_content_chars: Minimum content length for nodes

        Returns:
            Generated MindMap
        """
        # Use config defaults
        max_depth = max_depth or config.mindmap.max_depth
        max_nodes_per_level = max_nodes_per_level or config.mindmap.max_nodes_per_level
        min_node_content_chars = min_node_content_chars or config.mindmap.min_node_content_chars

        # Get nodes from index store
        if not self.index_store:
            raise ValueError("Index store not configured")

        # Get root nodes (document roots)
        root_nodes = self.index_store.get_root_nodes()

        # Find the root node for our document
        root_node = None
        for node in root_nodes:
            if node.source_file and document_id in node.source_file:
                root_node = node
                break

        if not root_node:
            raise ValueError(f"Document {document_id} not found in index")

        # Build mind map tree
        mindmap = MindMap(
            document_id=document_id,
            title=title or root_node.title,
            status=MindMapStatus.GENERATING,
        )

        mindmap.root = self._build_tree(
            root_node,
            self.index_store,
            depth=0,
            max_depth=max_depth,
            max_nodes_per_level=max_nodes_per_level,
            min_node_content_chars=min_node_content_chars,
        )

        mindmap.status = MindMapStatus.COMPLETED
        mindmap.generated_at = datetime.now()

        # Save to store
        self.store.create(mindmap)

        return mindmap

    def _build_tree(
        self,
        node: Node,
        index_store: Any,
        depth: int,
        max_depth: int,
        max_nodes_per_level: int,
        min_node_content_chars: int,
    ) -> MindMapNode:
        """
        Recursively build a MindMapNode tree from an IndexNode.

        Args:
            node: Source Node
            index_store: Index store for fetching children
            depth: Current depth
            max_depth: Maximum depth
            max_nodes_per_level: Max nodes per level
            min_node_content_chars: Minimum content length

        Returns:
            MindMapNode tree
        """
        # Truncate text if too long
        max_text_chars = config.mindmap.max_node_text_chars
        text = node.title
        if len(text) > max_text_chars:
            text = text[:max_text_chars] + "..."

        mindmap_node = MindMapNode(
            text=text,
            metadata={
                "node_type": node.node_type,
                "source_file": node.source_file,
            },
        )

        # Stop if we've reached max depth
        if depth >= max_depth:
            mindmap_node.metadata["truncated"] = "max_depth"
            return mindmap_node

        # Get children
        children = index_store.get_children(node.id)

        # Filter out nodes with too little content
        if min_node_content_chars > 0:
            children = [
                c for c in children if c.content and len(c.content) >= min_node_content_chars
            ]

        # Limit nodes per level
        if len(children) > max_nodes_per_level:
            # Sort by content length to prefer substantial nodes
            children = sorted(
                children,
                key=lambda c: len(c.content or ""),
                reverse=True,
            )[:max_nodes_per_level]
            mindmap_node.metadata["truncated"] = f"max_nodes_per_level ({max_nodes_per_level})"

        # Recursively build children
        for child in children:
            child_node = self._build_tree(
                child,
                index_store,
                depth + 1,
                max_depth,
                max_nodes_per_level,
                min_node_content_chars,
            )
            mindmap_node.children.append(child_node)

        return mindmap_node

    def get_mindmap(self, mindmap_id: str) -> Optional[MindMap]:
        """Get a mind map by ID."""
        return self.store.get(mindmap_id)

    def get_mindmap_for_document(self, document_id: str) -> Optional[MindMap]:
        """Get the latest mind map for a document."""
        return self.store.get_by_document(document_id)

    def list_mindmaps_for_document(self, document_id: str) -> List[MindMap]:
        """List all mind maps for a document."""
        return self.store.list_by_document(document_id)

    def delete_mindmap(self, mindmap_id: str) -> bool:
        """Delete a mind map."""
        return self.store.delete(mindmap_id)

    def to_mermaid(self, mindmap: MindMap) -> str:
        """
        Convert a mind map to Mermaid.js code.

        Args:
            mindmap: Mind map to convert

        Returns:
            Mermaid.js graph code
        """
        if not mindmap.root:
            return ""

        lines = ["graph TD"]

        # Process tree and generate Mermaid nodes
        self._mermaid_node(lines, mindmap.root, mindmap.root.id)

        return "\n".join(lines)

    def _mermaid_node(
        self,
        lines: List[str],
        node: MindMapNode,
        parent_id: str | None,
    ) -> None:
        """Recursively add nodes to Mermaid code."""
        node_id = node.id.replace("-", "_")

        # Add node definition
        safe_text = node.text.replace('"', "'").replace("\n", " ")
        lines.append(f'    {node_id}["{safe_text}"]')

        # Add edge from parent
        if parent_id and parent_id != node.id:
            parent_safe = parent_id.replace("-", "_")
            lines.append(f"    {parent_safe} --> {node_id}")

        # Process children
        for child in node.children:
            self._mermaid_node(lines, child, node.id)

    def to_outline(self, mindmap: MindMap, max_depth: int = 10) -> str:
        """
        Convert a mind map to a markdown outline.

        Args:
            mindmap: Mind map to convert
            max_depth: Maximum depth to render

        Returns:
            Markdown outline string
        """
        if not mindmap.root:
            return ""

        return mindmap.to_markdown(level=max_depth)
