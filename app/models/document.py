"""Document data model"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, Optional
import uuid


class DocumentStatus(Enum):
    """Processing status of a document."""

    PENDING = "pending"
    PROCESSING = "processing"
    INDEXED = "indexed"
    FAILED = "failed"


class DocumentFormat(Enum):
    """Supported document formats."""

    PDF = "pdf"
    EPUB = "epub"
    MOBI = "mobi"
    TXT = "txt"


@dataclass
class Document:
    """
    Represents an imported document in the knowledge base.
    """

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    title: str = ""
    author: Optional[str] = None
    format: DocumentFormat = DocumentFormat.PDF
    file_path: str = ""
    status: DocumentStatus = DocumentStatus.PENDING
    node_count: int = 0
    total_chars: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    error_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "author": self.author,
            "format": self.format.value,
            "file_path": self.file_path,
            "status": self.status.value,
            "node_count": self.node_count,
            "total_chars": self.total_chars,
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "error_message": self.error_message,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Document":
        return cls(
            id=data["id"],
            title=data.get("title", ""),
            author=data.get("author"),
            format=DocumentFormat(data.get("format", "pdf")),
            file_path=data.get("file_path", ""),
            status=DocumentStatus(data.get("status", "pending")),
            node_count=data.get("node_count", 0),
            total_chars=data.get("total_chars", 0),
            metadata=data.get("metadata", {}),
            created_at=datetime.fromisoformat(data["created_at"])
            if "created_at" in data
            else datetime.now(),
            updated_at=datetime.fromisoformat(data["updated_at"])
            if "updated_at" in data
            else datetime.now(),
            error_message=data.get("error_message"),
        )
