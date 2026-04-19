"""IndexStore interface for knowledge index."""

from abc import ABC, abstractmethod
from typing import List, Optional

from arks.index.node import Node


class IndexStore(ABC):
    """
    Abstract interface for index storage.

    Implementations can use JSON files, databases, or vector stores.
    """

    @abstractmethod
    def get_node(self, node_id: str) -> Optional[Node]:
        """Retrieve a single node by ID."""
        pass

    @abstractmethod
    def get_children(self, node_id: str) -> List[Node]:
        """
        Return children nodes with summaries for tree navigation.

        Args:
            node_id: The parent node ID

        Returns:
            List of child nodes
        """
        pass

    @abstractmethod
    def search_nodes(self, query: str, top_k: int = 5) -> List[Node]:
        """
        Full-text or BM25 search.

        Args:
            query: Search query
            top_k: Maximum number of results

        Returns:
            List of top-k matching nodes
        """
        pass

    def search_embeddings(self, query: str, top_k: int = 5) -> List[Node]:
        """
        Semantic search via embeddings.

        Default implementation returns empty list.
        Override to enable embedding-based retrieval.

        Args:
            query: Search query
            top_k: Maximum number of results

        Returns:
            List of top-k matching nodes
        """
        return []

    @abstractmethod
    def get_root_nodes(self) -> List[Node]:
        """Return top-level root nodes (nodes with no parent)."""
        pass

    @abstractmethod
    def get_all_nodes(self) -> List[Node]:
        """Return all nodes in the index."""
        pass
