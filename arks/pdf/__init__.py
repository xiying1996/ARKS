"""PDF import module for ARKS.

Provides PDF parsing, chunking, and indexing capabilities.

Usage:
    from arks.pdf import PDFImporter

    importer = PDFImporter()
    nodes = importer.import_file("document.pdf")

    # Or use with a custom LLM for summary generation
    from arks.models.deepseek_v3 import DeepSeekV3Executor
    executor = DeepSeekV3Executor(config)
    importer = PDFImporter(llm_client=executor)
    nodes = importer.import_file("document.pdf")
"""

from typing import Any, Optional, cast

from arks.pdf.indexer import PDFIndexer, PDFIndexStore
from arks.pdf.parser import PDFParser, PageContent
from arks.pdf.chunker import PDFChunker, TextChunk, ChunkResult, HeadingLevel


class PDFImporter:
    """
    High-level PDF import interface.

    Combines parsing, chunking, and indexing into a single operation.

    Example:
        importer = PDFImporter()
        nodes = importer.import_file("document.pdf")

        # Add to an index store
        from arks.pdf.indexer import PDFIndexStore
        store = PDFIndexStore()
        store.add_nodes(nodes)

        # Search
        results = store.search_nodes("query")
    """

    def __init__(self, llm_client=None):
        """
        Initialize PDF importer.

        Args:
            llm_client: Optional LLM client for summary generation
        """
        self._indexer = PDFIndexer(llm_client=llm_client)

    def import_file(self, pdf_path: str, source_name: Optional[str] = None) -> list:
        """
        Import a PDF file and return Node objects.

        Args:
            pdf_path: Path to PDF file
            source_name: Optional source name (defaults to filename)

        Returns:
            List of Node objects representing the PDF content
        """
        return cast(list[Any], self._indexer.import_file(pdf_path, source_name))


__all__ = [
    "PDFImporter",
    "PDFIndexer",
    "PDFIndexStore",
    "PDFParser",
    "PDFChunker",
    "TextChunk",
    "ChunkResult",
    "PageContent",
    "HeadingLevel",
]
