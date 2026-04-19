"""Session service for managing conversations"""

from typing import List, Optional

from app.models.session import Message, Session
from app.storage.database import Database, get_db
from app.storage.session_store import SessionStore
from app_config import config


class SessionService:
    """Service for managing conversation sessions."""

    def __init__(self, db: Database | None = None):
        """
        Initialize session service.

        Args:
            db: Database instance
        """
        self.db = db or get_db()
        self.store = SessionStore(self.db)

    def create_session(
        self,
        title: str | None = None,
        document_ids: List[str] | None = None,
    ) -> Session:
        """
        Create a new session.

        Args:
            title: Optional session title
            document_ids: Optional list of associated document IDs

        Returns:
            Created session
        """
        session = Session(
            title=title or config.chat.default_session_title,
            document_ids=document_ids or [],
        )
        return self.store.create_session(session)

    def get_session(self, session_id: str) -> Optional[Session]:
        """
        Get a session with its messages.

        Args:
            session_id: Session ID

        Returns:
            Session if found
        """
        return self.store.get_session(session_id)

    def list_sessions(
        self,
        document_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Session]:
        """
        List sessions.

        Args:
            document_id: Optional filter by document
            limit: Max results
            offset: Offset for pagination

        Returns:
            List of sessions
        """
        return self.store.list_sessions(
            document_id=document_id,
            limit=limit,
            offset=offset,
        )

    def update_session(
        self,
        session_id: str,
        title: str | None = None,
        document_ids: List[str] | None = None,
        is_active: bool | None = None,
    ) -> Optional[Session]:
        """
        Update a session.

        Args:
            session_id: Session ID
            title: New title
            document_ids: New document IDs
            is_active: New active status

        Returns:
            Updated session
        """
        session = self.store.get_session(session_id)
        if not session:
            return None

        if title is not None:
            session.title = title
        if document_ids is not None:
            session.document_ids = document_ids
        if is_active is not None:
            session.is_active = is_active

        return self.store.update_session(session)

    def delete_session(self, session_id: str) -> bool:
        """
        Delete a session and its messages.

        Args:
            session_id: Session ID

        Returns:
            True if deleted
        """
        return self.store.delete_session(session_id)

    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        quality_score: float | None = None,
        source_nodes: List[str] | None = None,
    ) -> Optional[Message]:
        """
        Add a message to a session.

        Args:
            session_id: Session ID
            role: Message role (user/assistant)
            content: Message content
            quality_score: Optional quality score
            source_nodes: Optional list of source node IDs

        Returns:
            Created message
        """
        session = self.store.get_session(session_id)
        if not session:
            return None

        message = Message(
            role=role,
            content=content,
            quality_score=quality_score,
            source_nodes=source_nodes or [],
        )

        return self.store.add_message(session_id, message)

    def get_recent_messages(self, session_id: str, n: int = 10) -> List[Message]:
        """
        Get recent messages from a session.

        Args:
            session_id: Session ID
            n: Number of recent messages

        Returns:
            List of recent messages (chronological order)
        """
        return self.store.get_recent_messages(session_id, n)

    def clear_messages(self, session_id: str) -> int:
        """
        Clear all messages from a session.

        Args:
            session_id: Session ID

        Returns:
            Number of messages cleared
        """
        return self.store.clear_messages(session_id)

    def get_history_for_context(
        self,
        session_id: str,
        max_turns: int | None = None,
    ) -> List[Message]:
        """
        Get message history formatted for LLM context.

        Args:
            session_id: Session ID
            max_turns: Maximum number of turns to include

        Returns:
            List of messages within the turn limit
        """
        max_turns = max_turns or config.chat.max_history_turns
        messages = self.store.get_recent_messages(session_id, n=max_turns * 2)
        return messages

    def format_history_for_prompt(
        self,
        session_id: str,
        max_turns: int | None = None,
    ) -> str:
        """
        Format session history as a string for prompt injection.

        Args:
            session_id: Session ID
            max_turns: Maximum turns to include

        Returns:
            Formatted history string
        """
        messages = self.get_history_for_context(session_id, max_turns)

        lines = []
        for msg in messages:
            if msg.role == "user":
                lines.append(f"User: {msg.content}")
            elif msg.role == "assistant":
                lines.append(f"Assistant: {msg.content}")

        return "\n".join(lines)
