"""EPUB parser using ebooklib"""

import hashlib
import re
import logging
from pathlib import Path
from typing import List, Optional

from arks.index.node import Node

from app.parsers.base import BaseParser, ParserFactory

logger = logging.getLogger(__name__)

# Security: Resource limits to prevent zip bomb attacks
MAX_EPUB_ITEMS = 1000  # Maximum number of items to extract
MAX_ITEM_SIZE = 10 * 1024 * 1024  # 10MB per item
MAX_TOTAL_EXTRACT = 100 * 1024 * 1024  # 100MB total

# Optional import - ebooklib may not be installed
try:
    from ebooklib import epub

    EBOOKLIB_AVAILABLE = True
except ImportError:
    EBOOKLIB_AVAILABLE = False


class EPUBParser(BaseParser):
    """Parser for EPUB files using ebooklib."""

    @property
    def supported_extensions(self) -> List[str]:
        return ["epub"]

    @property
    def supported_mime_types(self) -> List[str]:
        return ["application/epub+zip"]

    def parse(self, file_path: str) -> List[Node]:
        """
        Parse an EPUB file and return Node tree.

        Args:
            file_path: Path to the EPUB file

        Returns:
            List of Node objects forming a tree structure
        """
        if not EBOOKLIB_AVAILABLE:
            raise ImportError(
                "ebooklib is required for EPUB parsing. Install it with: pip install ebooklib"
            )

        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"EPUB file not found: {file_path}")

        source = path.stem

        # Read the EPUB
        book = epub.read_epub(file_path)

        # Security: Enumerate items first to check limits
        all_items = list(book.get_items())
        if len(all_items) > MAX_EPUB_ITEMS:
            logger.warning(
                f"EPUB has {len(all_items)} items, exceeding limit {MAX_EPUB_ITEMS}. Truncating."
            )
            all_items = all_items[:MAX_EPUB_ITEMS]

        # Get metadata with bounds checking (prevents IndexError)
        title = book.get_metadata("DC", "title")
        author = book.get_metadata("DC", "creator")
        doc_title = title[0][0] if title and len(title) > 0 and len(title[0]) > 0 else source
        doc_author = author[0][0] if author and len(author) > 0 and len(author[0]) > 0 else None

        # Build chapter structure
        chapters = []
        total_size = 0
        for item in all_items:
            if item.get_type() == 9:  # EPUBItem.ITEM_DOCUMENT
                content = item.get_content()
                # Security: Check individual item size to prevent zip bomb
                if len(content) > MAX_ITEM_SIZE:
                    logger.warning(
                        f"Skipping oversized item {item.get_name()}: {len(content)} bytes"
                    )
                    continue
                total_size += len(content)
                # Security: Check total size limit
                if total_size > MAX_TOTAL_EXTRACT:
                    logger.warning(
                        f"Total extracted size exceeds limit {MAX_TOTAL_EXTRACT}, stopping early"
                    )
                    break
                content = content.decode("utf-8", errors="ignore")
                # Extract text from HTML
                text = self._html_to_text(content)
                if text.strip():
                    # Use filename or section title as chapter title
                    chapter_title = item.get_name()
                    if chapter_title.endswith(".xhtml") or chapter_title.endswith(".html"):
                        chapter_title = chapter_title.rsplit(".", 1)[0]
                    chapters.append(
                        {
                            "title": chapter_title,
                            "content": text,
                        }
                    )

        # Build Node tree
        nodes = self._build_tree(chapters, source, doc_title, doc_author)
        return nodes

    def parse_streaming(self, file_path: str):
        """
        Stream parse an EPUB in chunks.

        Yields batches of 1000 nodes at a time.
        """
        nodes = self.parse(file_path)
        for i in range(0, len(nodes), 1000):
            yield nodes[i : i + 1000]

    def _html_to_text(self, html: str) -> str:
        """Convert HTML content to plain text."""
        # Remove script and style content
        html = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
        html = re.sub(r"<style[^>]*>.*?</style>", "", html, flags=re.DOTALL | re.IGNORECASE)

        # Replace block elements with newlines
        html = re.sub(r"<(?:p|div|h[1-6]|br)[^>]*>", "\n", html, flags=re.IGNORECASE)

        # Remove all remaining tags
        text = re.sub(r"<[^>]+>", "", html)

        # Normalize whitespace
        text = re.sub(r"\n\s*\n", "\n\n", text)
        text = re.sub(r"[ \t]+", " ", text)

        return text.strip()

    def _build_tree(
        self, chapters: List[dict], source: str, doc_title: str, doc_author: Optional[str]
    ) -> List[Node]:
        """Build a hierarchical Node tree from chapters."""
        # Create root node
        root_id = self._generate_id(f"{source}_root")
        root_node = Node(
            id=root_id,
            title=doc_title,
            summary=f"Document: {doc_title}" + (f" by {doc_author}" if doc_author else ""),
            content=None,
            children_ids=[],
            metadata={"type": "document_root", "source": source},
            source_file=source,
        )

        all_nodes = [root_node]

        # Create chapter nodes
        chapter_nodes = []
        for i, chapter in enumerate(chapters):
            chapter_id = self._generate_id(f"{source}_chapter_{i}")
            chapter_content = chapter["content"]

            # Truncate content if too long
            if len(chapter_content) > 5000:
                summary = chapter_content[:200] + "..."
            else:
                summary = (
                    chapter_content[:200] + "..." if len(chapter_content) > 200 else chapter_content
                )

            chapter_node = Node(
                id=chapter_id,
                title=chapter["title"] or f"Chapter {i + 1}",
                summary=summary,
                content=chapter_content,
                children_ids=[],
                metadata={
                    "type": "chapter",
                    "index": i,
                },
                source_file=source,
            )
            chapter_nodes.append(chapter_node)
            all_nodes.append(chapter_node)

        # Set chapter children on root
        root_node.children_ids = [n.id for n in chapter_nodes]

        return all_nodes

    def _generate_id(self, prefix: str) -> str:
        """Generate a unique ID from a prefix."""
        hash_suffix = hashlib.md5(prefix.encode()).hexdigest()[:8]
        safe_prefix = "".join(c if c.isalnum() else "_" for c in prefix)
        return f"{safe_prefix}_{hash_suffix}"


if EBOOKLIB_AVAILABLE:
    ParserFactory.register(EPUBParser())
