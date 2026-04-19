"""PDF to Node tree indexer with optional LLM summary generation."""

import hashlib
import logging
from pathlib import Path
from typing import List, Optional, Callable, cast

from arks.index.node import Node
from arks.pdf.chunker import PDFChunker, TextChunk, ChunkResult

logger = logging.getLogger(__name__)


class PDFIndexer:
    """
    Indexer that converts PDF chunks into Node trees.

    Builds a hierarchical tree structure from PDF content:
    - Root node (the PDF itself)
    - Chapter nodes
    - Section/subsection nodes
    - Leaf nodes (paragraphs)

    Optionally generates summaries for long content using LLM.
    """

    # Content length threshold for requiring summary generation
    SUMMARY_THRESHOLD = 500

    SYSTEM_PROMPT = """你是一个文档摘要专家。请为给定内容生成简洁的摘要。

要求：
1. 摘要长度控制在50-100字
2. 提取核心观点和关键信息
3. 使用原文语言"""

    def __init__(
        self,
        llm_client=None,  # Optional LLM client for summary generation
        summary_provider: Optional[Callable[[str], str]] = None,
    ):
        """
        Initialize PDF indexer.

        Args:
            llm_client: Optional LLM client (must have generate(prompt, system_prompt) method)
            summary_provider: Optional async function that takes text and returns summary
        """
        self._chunker = PDFChunker()
        self._llm_client = llm_client
        self._summary_provider = summary_provider

    def import_file(self, pdf_path: str, source_name: Optional[str] = None) -> List[Node]:
        """
        Import a PDF file and convert to Node tree.

        Args:
            pdf_path: Path to PDF file
            source_name: Optional source name (defaults to filename)

        Returns:
            List of Node objects (root first, then children)
        """
        path = Path(pdf_path)
        if not path.exists():
            raise FileNotFoundError(f"PDF file not found: {pdf_path}")

        source = source_name or path.stem

        # Chunk the PDF
        result = self._chunker.chunk_file(pdf_path)

        # Build node tree from chunks
        return self._build_tree(result.chunks, source)

    def import_chunks(self, chunks: List[TextChunk], source: str) -> List[Node]:
        """
        Import pre-chunked content.

        Args:
            chunks: List of TextChunk objects
            source: Source identifier (e.g., PDF filename)

        Returns:
            List of Node objects
        """
        result = ChunkResult(chunks=chunks)
        return self._build_tree(result.chunks, source)

    def _build_tree(self, chunks: List[TextChunk], source: str) -> List[Node]:
        """
        Build hierarchical Node tree from chunks.

        Args:
            chunks: List of TextChunks (should be ordered)
            source: Source file identifier

        Returns:
            List of Node objects with parent-child relationships established
        """
        # Create a virtual root node for the source
        root_id = self._generate_id(f"{source}_root")
        root_node = Node(
            id=root_id,
            title=source,
            summary=f"Document: {source}",
            content=None,
            children_ids=[],
            metadata={"type": "document_root", "source": source},
            source_file=source,
        )

        all_nodes = [root_node]
        node_stack: List[tuple[Node, int]] = [(root_node, 0)]  # (node, level)
        _chapter_counter = 0  # Reserved for future chapter numbering

        for chunk in chunks:
            if chunk.is_empty:
                continue

            # Generate node ID
            if chunk.is_heading:
                node_id = self._generate_id(f"{source}_{chunk.title}")
            else:
                node_id = self._generate_id(f"{source}_para_{len(all_nodes)}")

            # Determine metadata type
            if chunk.level == 1:
                node_type = "chapter"
            elif chunk.level == 2:
                node_type = "section"
            elif chunk.level == 3:
                node_type = "subsection"
            else:
                node_type = "paragraph"

            # Generate summary if content is long
            summary = chunk.title if chunk.is_heading else ""
            if len(chunk.content) > self.SUMMARY_THRESHOLD and not chunk.is_heading:
                summary = self._generate_summary(chunk.content)
            elif not chunk.is_heading:
                # For short content, use truncated content as summary
                summary = chunk.content[:100] + "..." if len(chunk.content) > 100 else chunk.content

            # Create the node
            node = Node(
                id=node_id,
                title=chunk.title or f"Paragraph {len(all_nodes)}",
                summary=summary,
                content=chunk.content,  # Always set content
                children_ids=[],
                metadata={
                    "type": node_type,
                    "page_start": chunk.page_start,
                    "page_end": chunk.page_end,
                },
                source_file=source,
            )

            # Find parent by popping stack until we find lower level
            while node_stack and node_stack[-1][1] >= chunk.level:
                node_stack.pop()

            if node_stack:
                parent_node = node_stack[-1][0]
                parent_node.children_ids.append(node.id)
                node.metadata["parent_id"] = parent_node.id

            all_nodes.append(node)
            node_stack.append((node, chunk.level))

        # Update root children
        root_node.children_ids = [
            n.id for n in all_nodes if n.metadata.get("parent_id") == root_node.id
        ]

        return all_nodes

    def _generate_id(self, prefix: str) -> str:
        """
        Generate a unique ID from a prefix.

        Args:
            prefix: String prefix

        Returns:
            Unique ID string
        """
        # Create a hash-based ID to ensure uniqueness and validity
        hash_suffix = hashlib.md5(prefix.encode()).hexdigest()[:8]
        safe_prefix = "".join(c if c.isalnum() else "_" for c in prefix)
        return f"{safe_prefix}_{hash_suffix}"

    def _generate_summary(self, content: str) -> str:
        """
        Generate a summary for long content.

        Args:
            content: Text content to summarize

        Returns:
            Generated summary
        """
        # Truncate if too long for LLM context
        truncated = content[:2000] if len(content) > 2000 else content

        if self._summary_provider:
            return self._summary_provider(truncated)

        if self._llm_client:
            try:
                response = self._llm_client.generate(
                    prompt=f"请为以下内容生成50-100字的简洁摘要：\n\n{truncated}",
                    system_prompt=self.SYSTEM_PROMPT,
                )
                return cast(str, response.content.strip())
            except Exception as e:
                logger.warning(f"LLM summary generation failed: {e}")

        # Fallback: return first 100 chars
        return content[:100] + "..."


class PDFIndexStore:
    """
    An in-memory IndexStore implementation for PDF content.

    Wraps a dict-based node storage with PDF-specific operations.
    """

    def __init__(self):
        """Initialize PDF index store."""
        self._nodes: dict[str, Node] = {}
        self._children_map: dict[str, list[str]] = {}
        self._source_files: set[str] = set()

    def add_nodes(self, nodes: List[Node]) -> None:
        """
        Add nodes to the store.

        Args:
            nodes: List of Node objects (root first)
        """
        for node in nodes:
            self._nodes[node.id] = node
            self._source_files.add(node.source_file or "")
            for child_id in node.children_ids:
                if child_id not in self._children_map:
                    self._children_map[node.id] = []
                if child_id not in self._children_map[node.id]:
                    self._children_map[node.id].append(child_id)

    def get_node(self, node_id: str) -> Optional[Node]:
        """Get a node by ID."""
        return self._nodes.get(node_id)

    def get_children(self, node_id: str) -> List[Node]:
        """Get children of a node."""
        child_ids = self._children_map.get(node_id, [])
        return [self._nodes[cid] for cid in child_ids if cid in self._nodes]

    def get_root_nodes(self) -> List[Node]:
        """Get root nodes (nodes with no parent)."""
        return [n for n in self._nodes.values() if n.metadata.get("type") == "document_root"]

    def get_all_nodes(self) -> List[Node]:
        """Get all nodes."""
        return list(self._nodes.values())

    def search_nodes(self, query: str, top_k: int = 5) -> List[Node]:
        """
        Simple text search over node summaries and content.

        Args:
            query: Search query
            top_k: Maximum results

        Returns:
            List of matching nodes
        """
        query_lower = query.lower()
        scored: list[tuple[float, Node]] = []

        for node in self._nodes.values():
            score = 0.0
            if query_lower in node.summary.lower():
                score += 2.0
            if query_lower in node.title.lower():
                score += 1.0
            if node.content and query_lower in node.content.lower():
                score += 0.5

            if score > 0:
                scored.append((score, node))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [node for _, node in scored[:top_k]]

    def get_by_source(self, source_file: str) -> List[Node]:
        """
        Get all nodes from a specific source file.

        Args:
            source_file: Source identifier

        Returns:
            List of nodes from that source
        """
        return [n for n in self._nodes.values() if n.source_file == source_file]

    def remove_by_source(self, source_file: str) -> int:
        """
        Remove all nodes from a specific source file.

        Args:
            source_file: Source identifier

        Returns:
            Number of nodes removed
        """
        to_remove = [nid for nid, n in self._nodes.items() if n.source_file == source_file]
        for nid in to_remove:
            del self._nodes[nid]
        self._source_files.discard(source_file)
        # Rebuild children map
        self._children_map = {
            pid: [cid for cid in cids if cid in self._nodes]
            for pid, cids in self._children_map.items()
            if pid in self._nodes
        }
        return len(to_remove)

    @property
    def sources(self) -> set[str]:
        """Get all source files in this store."""
        return self._source_files.copy()
