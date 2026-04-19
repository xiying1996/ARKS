"""Index manager for unified document indexing"""

import json
from pathlib import Path
from typing import List, Optional

from arks.index.node import Node
from arks.index.json_store import JSONIndexStore


class IndexManager:
    """
    Manages the unified document index.

    Loads existing index and allows adding new document nodes.
    """

    def __init__(self, index_path: str = "data/index.json"):
        """
        Initialize index manager.

        Args:
            index_path: Path to the unified index JSON file
        """
        self.index_path = Path(index_path)
        self._ensure_index_exists()
        self._store = JSONIndexStore(str(self.index_path))

    def _ensure_index_exists(self) -> None:
        """Ensure the index file exists with valid structure."""
        if not self.index_path.exists():
            self.index_path.parent.mkdir(parents=True, exist_ok=True)
            # Create empty index
            self._save_index({"nodes": [], "root_id": None})

    def _save_index(self, data: dict) -> None:
        """Save index data to JSON file."""
        with open(self.index_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def add_nodes(self, nodes: List[Node]) -> None:
        """
        Add nodes to the index.

        Args:
            nodes: List of Node objects to add
        """
        if not nodes:
            return

        # Load current index
        with open(self.index_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        existing_ids = {n["id"] for n in data.get("nodes", [])}

        # Add new nodes
        for node in nodes:
            if node.id not in existing_ids:
                data["nodes"].append(node.to_dict())

        # Update root_id if needed
        if data.get("root_id") is None and nodes:
            # Set first root node as the index root
            for node in nodes:
                if node.metadata.get("type") == "document_root":
                    data["root_id"] = node.id
                    break

        # Save updated index
        self._save_index(data)

        # Reload the store
        self._store = JSONIndexStore(str(self.index_path))

    def search(self, query: str, top_k: int = 10) -> List[Node]:
        """
        Search the index.

        Args:
            query: Search query
            top_k: Number of results

        Returns:
            List of matching nodes
        """
        return self._store.search_nodes(query, top_k=top_k)

    def get_all_nodes(self) -> List[Node]:
        """Get all nodes from the index."""
        return self._store.get_all_nodes()

    def get_root_nodes(self) -> List[Node]:
        """Get root nodes (documents)."""
        return self._store.get_root_nodes()

    def get_document_nodes(self, document_title: str) -> List[Node]:
        """
        Get all nodes for a specific document.

        Args:
            document_title: Document title to search for

        Returns:
            List of nodes belonging to the document
        """
        all_nodes = self._store.get_all_nodes()
        return [n for n in all_nodes if n.source_file and document_title in n.source_file]

    def clear(self) -> None:
        """Clear the entire index."""
        self._save_index({"nodes": [], "root_id": None})
        self._store = JSONIndexStore(str(self.index_path))


# Global instance
_index_manager: Optional[IndexManager] = None


def get_index_manager() -> IndexManager:
    """Get the global index manager instance."""
    global _index_manager
    if _index_manager is None:
        _index_manager = IndexManager()
    return _index_manager
