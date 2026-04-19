"""Mind map storage layer"""

import json
from datetime import datetime
from typing import List, Optional

from app.models.mindmap import MindMap, MindMapStatus
from app.storage.database import Database


class MindMapStore:
    """CRUD operations for mind maps."""

    def __init__(self, db: Database):
        """
        Initialize mind map store.

        Args:
            db: Database instance
        """
        self.db = db

    def create(self, mindmap: MindMap) -> MindMap:
        """
        Create a new mind map.

        Args:
            mindmap: Mind map to create

        Returns:
            Created mind map
        """
        with self.db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO mindmaps (id, document_id, title, data, status, generated_at, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mindmap.id,
                    mindmap.document_id,
                    mindmap.title,
                    json.dumps(mindmap.to_dict()),
                    mindmap.status.value,
                    mindmap.generated_at.isoformat(),
                    json.dumps(mindmap.metadata),
                ),
            )
        return mindmap

    def get(self, mindmap_id: str) -> Optional[MindMap]:
        """
        Get a mind map by ID.

        Args:
            mindmap_id: Mind map ID

        Returns:
            Mind map if found, None otherwise
        """
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM mindmaps WHERE id = ?",
                (mindmap_id,),
            )
            row = cursor.fetchone()

        if row is None:
            return None

        return self._row_to_mindmap(row)

    def get_by_document(self, document_id: str) -> Optional[MindMap]:
        """
        Get the mind map for a document.

        Args:
            document_id: Document ID

        Returns:
            Mind map if found, None otherwise
        """
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                """
                SELECT * FROM mindmaps
                WHERE document_id = ? AND status = ?
                ORDER BY generated_at DESC
                LIMIT 1
                """,
                (document_id, MindMapStatus.COMPLETED.value),
            )
            row = cursor.fetchone()

        if row is None:
            return None

        return self._row_to_mindmap(row)

    def list_by_document(self, document_id: str) -> List[MindMap]:
        """
        List all mind maps for a document.

        Args:
            document_id: Document ID

        Returns:
            List of mind maps
        """
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM mindmaps WHERE document_id = ? ORDER BY generated_at DESC",
                (document_id,),
            )
            rows = cursor.fetchall()

        return [self._row_to_mindmap(row) for row in rows]

    def update(self, mindmap: MindMap) -> MindMap:
        """
        Update an existing mind map.

        Args:
            mindmap: Mind map with updated fields

        Returns:
            Updated mind map
        """
        with self.db.get_connection() as conn:
            conn.execute(
                """
                UPDATE mindmaps SET
                    title = ?,
                    data = ?,
                    status = ?,
                    metadata = ?
                WHERE id = ?
                """,
                (
                    mindmap.title,
                    json.dumps(mindmap.to_dict()),
                    mindmap.status.value,
                    json.dumps(mindmap.metadata),
                    mindmap.id,
                ),
            )
        return mindmap

    def delete(self, mindmap_id: str) -> bool:
        """
        Delete a mind map by ID.

        Args:
            mindmap_id: Mind map ID

        Returns:
            True if deleted, False if not found
        """
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                "DELETE FROM mindmaps WHERE id = ?",
                (mindmap_id,),
            )
            return cursor.rowcount > 0

    def _row_to_mindmap(self, row) -> MindMap:
        """Convert a database row to a MindMap."""
        data = json.loads(row["data"])
        return MindMap(
            id=row["id"],
            document_id=row["document_id"],
            title=row["title"],
            status=MindMapStatus(row["status"]),
            generated_at=datetime.fromisoformat(row["generated_at"]),
            metadata=json.loads(row["metadata"]) if row["metadata"] else {},
            **data,  # Unpack data which contains root, etc.
        )
