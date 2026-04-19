"""PDF parser using existing ARKS PDFIndexer"""

from pathlib import Path
from typing import List

from arks.index.node import Node
from arks.pdf.indexer import PDFIndexer

from app.parsers.base import BaseParser, ParserFactory


class PDFParser(BaseParser):
    """Parser for PDF files using ARKS PDFIndexer."""

    @property
    def supported_extensions(self) -> List[str]:
        return ["pdf"]

    @property
    def supported_mime_types(self) -> List[str]:
        return ["application/pdf"]

    def parse(self, file_path: str) -> List[Node]:
        """
        Parse a PDF file and return Node tree.

        Args:
            file_path: Path to the PDF file

        Returns:
            List of Node objects forming a tree structure
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"PDF file not found: {file_path}")

        indexer = PDFIndexer()
        nodes = indexer.import_file(file_path, source_name=path.stem)

        # Mark all nodes with source file
        source = path.stem
        for node in nodes:
            node.source_file = source

        return nodes

    def parse_streaming(self, file_path: str):
        """
        Stream parse a PDF in chunks.

        For PDFs, we use the chunker directly to yield chunks.
        Each chunk is converted to a Node.
        """
        from arks.pdf.chunker import PDFChunker

        path = Path(file_path)
        source = path.stem

        chunker = PDFChunker()
        indexer = PDFIndexer()

        # Chunk the PDF first
        result = chunker.chunk_file(file_path)

        # Yield in batches of 1000 nodes
        batch = []
        for chunk in result.chunks:
            node = self._chunk_to_node(chunk, source, indexer)
            batch.append(node)

            if len(batch) >= 1000:
                yield batch
                batch = []

        if batch:
            yield batch

    def _chunk_to_node(self, chunk, source: str, indexer: PDFIndexer) -> Node:
        """Convert a TextChunk to a Node."""

        if chunk.is_heading:
            node_id = indexer._generate_id(f"{source}_{chunk.title}")
            node_type = (
                "chapter" if chunk.level == 1 else "section" if chunk.level == 2 else "subsection"
            )
        else:
            node_id = indexer._generate_id(f"{source}_para_{chunk.content[:50]}")
            node_type = "paragraph"

        summary = (
            chunk.title
            if chunk.is_heading
            else chunk.content[:100] + "..."
            if len(chunk.content) > 100
            else chunk.content
        )

        return Node(
            id=node_id,
            title=chunk.title or "Content",
            summary=summary,
            content=chunk.content,
            children_ids=[],
            metadata={
                "type": node_type,
                "page_start": chunk.page_start,
                "page_end": chunk.page_end,
            },
            source_file=source,
        )


# Register the parser
ParserFactory.register(PDFParser())
