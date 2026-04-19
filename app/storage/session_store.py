"""Session and message storage layer"""

import json
from datetime import datetime
from typing import List, Optional

from app.models.session import Session, Message
from app.storage.database import Database


class SessionStore:
    """CRUD operations for sessions and messages."""

    def __init__(self, db: Database):
        """
        Initialize session store.

        Args:
            db: Database instance
        """
        self.db = db

    # Session operations

    def create_session(self, session: Session) -> Session:
        """
        Create a new session.

        Args:
            session: Session to create

        Returns:
            Created session
        """
        with self.db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO sessions (id, title, document_ids, created_at, updated_at, is_active)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    session.id,
                    session.title,
                    json.dumps(session.document_ids),
                    session.created_at.isoformat(),
                    session.updated_at.isoformat(),
                    1 if session.is_active else 0,
                ),
            )
        return session

    def get_session(self, session_id: str) -> Optional[Session]:
        """
        Get a session by ID.

        Args:
            session_id: Session ID

        Returns:
            Session if found, None otherwise
        """
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM sessions WHERE id = ?",
                (session_id,),
            )
            row = cursor.fetchone()

        if row is None:
            return None

        session = self._row_to_session(row)
        session.messages = self._get_messages(session_id)
        return session

    def list_sessions(
        self,
        document_id: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Session]:
        """
        List sessions with optional filtering.

        Args:
            document_id: Filter by document ID (checks if document_ids contains it)
            limit: Maximum results
            offset: Offset for pagination

        Returns:
            List of sessions
        """
        if document_id:
            # Filter by document_id in the JSON array
            query = """
                SELECT * FROM sessions
                WHERE document_ids LIKE ?
                ORDER BY updated_at DESC
                LIMIT ? OFFSET ?
            """
            params = [f'%"{document_id}"%', limit, offset]
        else:
            query = """
                SELECT * FROM sessions
                ORDER BY updated_at DESC
                LIMIT ? OFFSET ?
            """
            params = [limit, offset]

        with self.db.get_connection() as conn:
            cursor = conn.execute(query, params)
            rows = cursor.fetchall()

        return [self._row_to_session(row) for row in rows]

    def update_session(self, session: Session) -> Session:
        """
        Update an existing session.

        Args:
            session: Session with updated fields

        Returns:
            Updated session
        """
        session.updated_at = datetime.now()

        with self.db.get_connection() as conn:
            conn.execute(
                """
                UPDATE sessions SET
                    title = ?,
                    document_ids = ?,
                    updated_at = ?,
                    is_active = ?
                WHERE id = ?
                """,
                (
                    session.title,
                    json.dumps(session.document_ids),
                    session.updated_at.isoformat(),
                    1 if session.is_active else 0,
                    session.id,
                ),
            )
        return session

    def delete_session(self, session_id: str) -> bool:
        """
        Delete a session and its messages.

        Args:
            session_id: Session ID

        Returns:
            True if deleted, False if not found
        """
        with self.db.get_connection() as conn:
            # Messages are deleted via CASCADE
            cursor = conn.execute(
                "DELETE FROM sessions WHERE id = ?",
                (session_id,),
            )
            return cursor.rowcount > 0

    # Message operations

    def add_message(self, session_id: str, message: Message) -> Message:
        """
        Add a message to a session.

        Args:
            session_id: Session ID
            message: Message to add

        Returns:
            Added message
        """
        with self.db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO messages (id, session_id, role, content, quality_score, source_nodes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message.id,
                    session_id,
                    message.role,
                    message.content,
                    message.quality_score,
                    json.dumps(message.source_nodes),
                    message.created_at.isoformat(),
                ),
            )

            # Update session's updated_at
            conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?",
                (datetime.now().isoformat(), session_id),
            )

        return message

    def _get_messages(self, session_id: str) -> List[Message]:
        """Get all messages for a session."""
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            )
            rows = cursor.fetchall()

        return [self._row_to_message(row) for row in rows]

    def get_recent_messages(self, session_id: str, n: int = 10) -> List[Message]:
        """
        Get the N most recent messages for a session.

        Args:
            session_id: Session ID
            n: Number of recent messages

        Returns:
            List of recent messages
        """
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                """
                SELECT * FROM messages
                WHERE session_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (session_id, n),
            )
            rows = cursor.fetchall()

        # Reverse to get chronological order
        messages = [self._row_to_message(row) for row in reversed(rows)]
        return messages

    def clear_messages(self, session_id: str) -> int:
        """
        Clear all messages for a session.

        Args:
            session_id: Session ID

        Returns:
            Number of messages deleted
        """
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                "DELETE FROM messages WHERE session_id = ?",
                (session_id,),
            )
            return cursor.rowcount

    def _row_to_session(self, row) -> Session:
        """Convert a database row to a Session."""
        return Session(
            id=row["id"],
            title=row["title"],
            document_ids=json.loads(row["document_ids"]) if row["document_ids"] else [],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            is_active=bool(row["is_active"]),
        )

    def _row_to_message(self, row) -> Message:
        """Convert a database row to a Message."""
        return Message(
            id=row["id"],
            role=row["role"],
            content=row["content"],
            quality_score=row["quality_score"],
            source_nodes=json.loads(row["source_nodes"]) if row["source_nodes"] else [],
            created_at=datetime.fromisoformat(row["created_at"]),
        )
