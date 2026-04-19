"""Node dataclass for knowledge graph."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Node:
    """
    Represents a node in the knowledge index tree.

    Attributes:
        id: Unique identifier for the node
        title: Display title for the node
        summary: Summary of this node and its children (used for routing)
        content: Detailed content (only leaf nodes or key nodes have this)
        children_ids: List of child node IDs
        metadata: Additional metadata (type, keywords, etc.)
        source_file: Source file path for PDF imported nodes (for namespace isolation)
    """

    id: str
    title: str
    summary: str
    content: Optional[str] = None
    children_ids: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    source_file: Optional[str] = None

    @property
    def is_leaf(self) -> bool:
        """Whether this is a leaf node (no children and has content)."""
        return len(self.children_ids) == 0 and self.content is not None

    @property
    def node_type(self) -> str:
        """Get the node type from metadata."""
        return str(self.metadata.get("type", "unknown"))

    @property
    def keywords(self) -> List[str]:
        """Get keywords from metadata."""
        return list(self.metadata.get("keywords", []))

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "id": self.id,
            "title": self.title,
            "summary": self.summary,
            "content": self.content,
            "children_ids": self.children_ids,
            "metadata": self.metadata,
            "source_file": self.source_file,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Node":
        """Create a Node from a dictionary."""
        return cls(
            id=data["id"],
            title=data["title"],
            summary=data["summary"],
            content=data.get("content"),
            children_ids=data.get("children_ids", []),
            metadata=data.get("metadata", {}),
            source_file=data.get("source_file"),
        )
