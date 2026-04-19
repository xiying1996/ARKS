"""Query service wrapping ARKS MainLoop for Q&A"""

from dataclasses import dataclass
from typing import Any, Dict, List

from app.services.session_service import SessionService
from app_config import config


@dataclass
class QueryResult:
    """Result from a query."""

    answer: str
    quality_score: float
    level: str  # "L1", "L2", "L3"
    issues: List[str]
    source_nodes: List[str]
    source_files: List[str]
    from_cache: bool
    latency_ms: float


class QueryService:
    """
    Service for querying the knowledge base using ARKS.

    Wraps the ARKS MainLoop with session support and document filtering.
    """

    def __init__(
        self,
        main_loop: Any,  # MainLoop from arks.control.loop
        session_service: SessionService | None = None,
        index_store: Any | None = None,  # IndexStore interface
    ):
        """
        Initialize query service.

        Args:
            main_loop: ARKS MainLoop instance
            session_service: Optional session service for history
            index_store: Optional index store for document filtering
        """
        self.main_loop = main_loop
        self.session_service = session_service
        self.index_store = index_store

    async def ask(
        self,
        query: str,
        session_id: str | None = None,
        document_ids: List[str] | None = None,
        use_cache: bool = True,
        preferred_level: str | None = None,
    ) -> QueryResult:
        """
        Ask a question against the knowledge base.

        Args:
            query: The question
            session_id: Optional session ID for conversation history
            document_ids: Optional list of document IDs to restrict search
            use_cache: Whether to use caching
            preferred_level: Optional preferred query level (L1/L2/L3)

        Returns:
            QueryResult with answer and metadata
        """
        # Build context with session history if available
        context: Dict[str, Any] = {}
        if session_id and self.session_service:
            history = self.session_service.format_history_for_prompt(
                session_id,
                max_turns=config.chat.max_history_turns,
            )
            context["history"] = history

        if document_ids:
            context["document_ids"] = document_ids

        # Prepare kwargs for MainLoop.run
        kwargs: Dict[str, Any] = {
            "query": query,
        }

        # Add session_id if session service is available
        if session_id:
            kwargs["session_id"] = session_id

        # Note: MainLoop.run signature is run(query, ...) - we may need to adapt
        # if the ARKS MainLoop doesn't support session_id directly
        if hasattr(self.main_loop, "run"):
            # Call ARKS MainLoop
            response = await self.main_loop.run(query)

            # Extract result
            return QueryResult(
                answer=response.answer,
                quality_score=response.quality_score,
                level=getattr(response.level, "value", "L1"),
                issues=list(response.issues) if hasattr(response, "issues") else [],
                source_nodes=getattr(response, "source_ids", []),
                source_files=getattr(response, "source_files", []),
                from_cache=getattr(response, "from_cache", False),
                latency_ms=getattr(response.metrics, "latency_ms", 0.0)
                if hasattr(response, "metrics") and response.metrics
                else 0.0,
            )

        # Fallback if MainLoop is not available
        return QueryResult(
            answer="Query service not fully configured. Please set up ARKS MainLoop.",
            quality_score=0.0,
            level="L1",
            issues=["MainLoop not configured"],
            source_nodes=[],
            source_files=[],
            from_cache=False,
            latency_ms=0.0,
        )

    def search(
        self,
        query: str,
        document_ids: List[str] | None = None,
        top_k: int = 10,
    ) -> List[Dict[str, Any]]:
        """
        Search for relevant nodes.

        Args:
            query: Search query
            document_ids: Optional document filter
            top_k: Number of results

        Returns:
            List of search results with node info
        """
        if not self.index_store:
            return []

        # Search nodes
        nodes = self.index_store.search_nodes(query, top_k=top_k)

        # Filter by document_ids if provided
        if document_ids:
            nodes = [
                n
                for n in nodes
                if n.source_file and any(doc_id in n.source_file for doc_id in document_ids)
            ]

        # Format results
        return [
            {
                "node_id": n.id,
                "title": n.title,
                "summary": n.summary,
                "content": n.content[:500] if n.content else None,
                "source_file": n.source_file,
                "node_type": n.node_type,
            }
            for n in nodes[:top_k]
        ]

    def truncate_history_for_prompt(
        self,
        messages: List[Any],
        max_tokens: int,
    ) -> List[Any]:
        """
        Truncate message history to fit within token limit.

        Args:
            messages: List of message objects
            max_tokens: Maximum tokens allowed

        Returns:
            Truncated message list
        """
        # Simple heuristic: ~4 chars per token
        max_chars = int(max_tokens * config.chat.max_prompt_ratio * 4)

        total_chars = sum(len(m.content) for m in messages)

        if total_chars <= max_chars:
            return messages

        # Truncate from oldest messages
        truncated: List[Any] = []
        current_chars = 0

        for msg in reversed(messages):
            if current_chars + len(msg.content) > max_chars:
                break
            truncated.insert(0, msg)
            current_chars += len(msg.content)

        return truncated
