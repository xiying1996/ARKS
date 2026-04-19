"""Mind map data model"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
import uuid


class MindMapStatus(Enum):
    """Generation status."""

    PENDING = "pending"
    GENERATING = "generating"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class MindMapNode:
    """A node in the mind map tree."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    text: str = ""
    children: List["MindMapNode"] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    collapsed: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "children": [c.to_dict() for c in self.children],
            "metadata": self.metadata,
            "collapsed": self.collapsed,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MindMapNode":
        return cls(
            id=data["id"],
            text=data["text"],
            children=[cls.from_dict(c) for c in data.get("children", [])],
            metadata=data.get("metadata", {}),
            collapsed=data.get("collapsed", False),
        )

    @classmethod
    def from_text(cls, text: str) -> "MindMapNode":
        """Create a leaf node from text."""
        return cls(id=str(uuid.uuid4()), text=text, children=[])


@dataclass
class MindMap:
    """A mind map generated from document structure."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    document_id: str = ""
    title: str = "Mind Map"
    root: Optional[MindMapNode] = None
    status: MindMapStatus = MindMapStatus.PENDING
    generated_at: datetime = field(default_factory=datetime.now)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "document_id": self.document_id,
            "title": self.title,
            "root": self.root.to_dict() if self.root else None,
            "status": self.status.value,
            "generated_at": self.generated_at.isoformat(),
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MindMap":
        return cls(
            id=data["id"],
            document_id=data["document_id"],
            title=data.get("title", "Mind Map"),
            root=MindMapNode.from_dict(data["root"]) if data.get("root") else None,
            status=MindMapStatus(data.get("status", "pending")),
            generated_at=datetime.fromisoformat(data["generated_at"])
            if "generated_at" in data
            else datetime.now(),
            metadata=data.get("metadata", {}),
        )

    def to_markdown(self, node: Optional[MindMapNode] = None, level: int = 0) -> str:
        """Convert mind map to markdown outline format."""
        if node is None:
            node = self.root
        if node is None:
            return ""

        indent = "  " * level
        lines = [f"{indent}- {node.text}"]
        for child in node.children:
            lines.append(self.to_markdown(child, level + 1))
        return "\n".join(lines)
