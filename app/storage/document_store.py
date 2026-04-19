"""Document storage layer"""

import json
from datetime import datetime
from typing import Any, List, Optional

from app.models.document import Document, DocumentFormat, DocumentStatus
from app.storage.database import Database


class DocumentStore:
    """CRUD operations for documents."""

    def __init__(self, db: Database):
        """
        Initialize document store.

        Args:
            db: Database instance
        """
        self.db = db

    def create(self, document: Document) -> Document:
        """
        Create a new document.

        Args:
            document: Document to create

        Returns:
            Created document
        """
        with self.db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    id, title, author, format, file_path, status,
                    node_count, total_chars, metadata, created_at, updated_at, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document.id,
                    document.title,
                    document.author,
                    document.format.value,
                    document.file_path,
                    document.status.value,
                    document.node_count,
                    document.total_chars,
                    json.dumps(document.metadata),
                    document.created_at.isoformat(),
                    document.updated_at.isoformat(),
                    document.error_message,
                ),
            )
        return document

    def get(self, document_id: str) -> Optional[Document]:
        """
        Get a document by ID.

        Args:
            document_id: Document ID

        Returns:
            Document if found, None otherwise
        """
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM documents WHERE id = ?",
                (document_id,),
            )
            row = cursor.fetchone()

        if row is None:
            return None

        return self._row_to_document(row)

    def list(
        self,
        status: Optional[DocumentStatus] = None,
        format: Optional[DocumentFormat] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Document]:
        """
        List documents with optional filtering.

        Args:
            status: Filter by status
            format: Filter by format
            limit: Maximum results
            offset: Offset for pagination

        Returns:
            List of documents
        """
        query = "SELECT * FROM documents WHERE 1=1"
        params: List[Any] = []

        if status:
            query += " AND status = ?"
            params.append(status.value)

        if format:
            query += " AND format = ?"
            params.append(format.value)

        query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with self.db.get_connection() as conn:
            cursor = conn.execute(query, params)
            rows = cursor.fetchall()

        return [self._row_to_document(row) for row in rows]

    def update(self, document: Document) -> Document:
        """
        Update an existing document.

        Args:
            document: Document with updated fields

        Returns:
            Updated document
        """
        document.updated_at = datetime.now()

        with self.db.get_connection() as conn:
            conn.execute(
                """
                UPDATE documents SET
                    title = ?,
                    author = ?,
                    format = ?,
                    file_path = ?,
                    status = ?,
                    node_count = ?,
                    total_chars = ?,
                    metadata = ?,
                    updated_at = ?,
                    error_message = ?
                WHERE id = ?
                """,
                (
                    document.title,
                    document.author,
                    document.format.value,
                    document.file_path,
                    document.status.value,
                    document.node_count,
                    document.total_chars,
                    json.dumps(document.metadata),
                    document.updated_at.isoformat(),
                    document.error_message,
                    document.id,
                ),
            )
        return document

    def delete(self, document_id: str) -> bool:
        """
        Delete a document by ID.

        Args:
            document_id: Document ID

        Returns:
            True if deleted, False if not found
        """
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                "DELETE FROM documents WHERE id = ?",
                (document_id,),
            )
            return cursor.rowcount > 0

    def count(self, status: Optional[DocumentStatus] = None) -> int:
        """
        Count documents with optional filtering.

        Args:
            status: Filter by status

        Returns:
            Number of documents
        """
        query = "SELECT COUNT(*) FROM documents"
        params = []

        if status:
            query += " WHERE status = ?"
            params.append(status.value)

        with self.db.get_connection() as conn:
            cursor = conn.execute(query, params)
            row = cursor.fetchone()

        return row[0] if row else 0

    def _row_to_document(self, row) -> Document:
        """Convert a database row to a Document."""
        return Document(
            id=row["id"],
            title=row["title"],
            author=row["author"],
            format=DocumentFormat(row["format"]),
            file_path=row["file_path"],
            status=DocumentStatus(row["status"]),
            node_count=row["node_count"],
            total_chars=row["total_chars"],
            metadata=json.loads(row["metadata"]) if row["metadata"] else {},
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            error_message=row["error_message"],
        )
