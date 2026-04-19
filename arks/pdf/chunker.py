"""Text chunking with hierarchical section detection."""

import re
from dataclasses import dataclass, field
from enum import IntEnum
from typing import List, Optional

from arks.pdf.parser import PageContent, PDFParser


class HeadingLevel(IntEnum):
    """Heading hierarchy levels."""

    CHAPTER = 1  # Main chapter (e.g., "Chapter 1", "第一章")
    SECTION = 2  # Section (e.g., "1.1", "1.1.1")
    SUBSECTION = 3  # Subsection
    UNKNOWN = 10  # Fallback level for detected headings


@dataclass
class TextChunk:
    """
    A text chunk representing a section or paragraph.

    Attributes:
        title: Section title (empty for paragraphs)
        level: Heading level (0 = paragraph)
        content: Full text content of this chunk
        page_start: Starting page number
        page_end: Ending page number
    """

    title: str
    level: int  # 0 = paragraph, 1 = chapter, 2 = section, etc.
    content: str
    page_start: int = 0
    page_end: int = 0

    @property
    def is_heading(self) -> bool:
        """Check if this chunk is a heading (non-zero level)."""
        return self.level > 0

    @property
    def is_empty(self) -> bool:
        """Check if chunk has no content."""
        return not self.content.strip()


@dataclass
class ChunkResult:
    """Result of chunking operation."""

    chunks: List[TextChunk] = field(default_factory=list)
    headings_found: int = 0
    paragraphs_found: int = 0
    fallback_used: bool = False  # True if title detection failed, used fallback


class PDFChunker:
    """
    PDF text chunker with hierarchical section detection.

    Detects headings by:
    1. Pattern matching (Chapter X, 1.1, 1.1.1, etc.)
    2. Font size analysis (if available)
    3. All-caps lines (for certain document types)

    Falls back to blank-line paragraph splitting if no headings found.
    """

    # Common heading patterns
    CHAPTER_PATTERNS = [
        r"^(Chapter|CHAPTER)\s+(\d+|[IVX]+)",  # Chapter 1, CHAPTER ONE
        r"^(第[一二三四五六七八九十百千\d]+[章节篇部])",  # 第一章, 第一篇
        r"^(Part|PART)\s+(\d+|[IVX]+)",  # Part 1
        r"^[IVX]+\.\s+",  # Roman numeral chapters
    ]

    SECTION_PATTERNS = [
        r"^\d+\.\d+\s+\S",  # 1.1 Title - must have text after number
        r"^\d+\.\d+\.\d+\s+\S",  # 1.1.1 Title
        r"^[A-Z]\.\s+\S",  # A. Title
        r"^(\([a-z]\))\s+\S",  # (a) Title
        r"^(\([\d]+\))\s+\S",  # (1) Title
    ]

    # Patterns for ALL-CAPS headings (common in legal/business docs)
    ALL_CAPS_MIN_LENGTH = 3
    ALL_CAPS_MAX_LENGTH = 100

    # Paragraph split pattern (multiple newlines or double newlines)
    PARAGRAPH_SPLIT = re.compile(r"\n\s*\n")

    def __init__(self, min_chunk_size: int = 50):
        """
        Initialize chunker.

        Args:
            min_chunk_size: Minimum character length for a valid paragraph
        """
        self._min_chunk_size = min_chunk_size
        self._parser = PDFParser()

    def chunk_file(self, pdf_path: str) -> ChunkResult:
        """
        Chunk a PDF file into sections.

        Args:
            pdf_path: Path to PDF file

        Returns:
            ChunkResult with list of TextChunks
        """
        # Parse PDF
        pages = self._parser.parse(pdf_path)

        # Filter header/footer
        pages = self._parser.filter_header_footer(pages)

        # Combine all text
        full_text = "\n\n".join(p.text for p in pages)

        # Detect headings and chunk
        chunks = self._split_into_chunks(full_text, pages)

        # Count results
        headings = sum(1 for c in chunks if c.is_heading)
        paragraphs = sum(1 for c in chunks if not c.is_heading)

        # Check if we used fallback
        fallback_used = headings == 0

        return ChunkResult(
            chunks=chunks,
            headings_found=headings,
            paragraphs_found=paragraphs,
            fallback_used=fallback_used,
        )

    def chunk_pages(self, pages: List[PageContent]) -> ChunkResult:
        """
        Chunk pre-parsed pages.

        Args:
            pages: List of PageContent objects

        Returns:
            ChunkResult with list of TextChunks
        """
        # Filter header/footer
        pages = self._parser.filter_header_footer(pages)

        # Combine all text
        full_text = "\n\n".join(p.text for p in pages)

        # Detect headings and chunk
        chunks = self._split_into_chunks(full_text, pages)

        # Count results
        headings = sum(1 for c in chunks if c.is_heading)
        paragraphs = sum(1 for c in chunks if not c.is_heading)

        return ChunkResult(
            chunks=chunks,
            headings_found=headings,
            paragraphs_found=paragraphs,
            fallback_used=headings == 0,
        )

    def _split_into_chunks(self, text: str, pages: List[PageContent]) -> List[TextChunk]:
        """
        Split text into chunks using heading detection.

        Strategy:
        - Each heading starts a new section
        - All content following a heading (until next heading) belongs to that section
        - Content can include both heading title AND body text

        Args:
            text: Full text content
            pages: Page info for page number tracking

        Returns:
            List of TextChunks
        """
        lines = text.split("\n")
        chunks: List[TextChunk] = []
        current_chunk_lines: List[str] = []
        current_level = 0
        current_title = ""
        current_page_start = 1

        def finish_chunk(
            title: str, level: int, lines: List[str], page_start: int
        ) -> Optional[TextChunk]:
            """Create a TextChunk from accumulated lines."""
            content = "\n".join(lines).strip()
            if not content:
                return None
            # Determine title from first line if no explicit title
            if not title:
                title = lines[0][:50] if lines else "Untitled"
            return TextChunk(
                title=title,
                level=level,
                content=content,
                page_start=page_start,
                page_end=page_start,
            )

        for i, line in enumerate(lines):
            stripped = line.strip()
            if not stripped:
                continue

            level, heading_type = self._detect_heading(stripped)

            if level > 0:
                # This is a heading - finish current chunk first
                if current_chunk_lines:
                    chunk = finish_chunk(
                        current_title, current_level, current_chunk_lines, current_page_start
                    )
                    if chunk:
                        chunks.append(chunk)
                    current_chunk_lines = []

                # Start new chunk - heading line becomes part of content
                current_title = stripped
                current_level = level
                current_chunk_lines = [stripped]  # Include heading in content

            else:
                # Regular paragraph content - accumulate
                if current_level == 0 and not current_title:
                    # Before any heading, treat as preamble
                    current_level = HeadingLevel.CHAPTER
                    current_title = "Introduction"
                    current_chunk_lines = [stripped]
                else:
                    current_chunk_lines.append(stripped)

        # Don't forget the last chunk
        if current_chunk_lines:
            chunk = finish_chunk(
                current_title, current_level, current_chunk_lines, current_page_start
            )
            if chunk:
                chunks.append(chunk)

        # If no headings detected at all, use fallback
        if not any(c.is_heading for c in chunks):
            return self._fallback_chunk(text, pages)

        return chunks

    def _detect_heading(self, line: str) -> tuple[int, str]:
        """
        Detect if a line is a heading and return its level.

        Args:
            line: A single line of text

        Returns:
            Tuple of (level, heading_type) where level=0 means not a heading
        """
        # Check chapter patterns first (highest priority)
        for pattern in self.CHAPTER_PATTERNS:
            if re.match(pattern, line, re.IGNORECASE):
                return HeadingLevel.CHAPTER, "chapter"

        # Check section patterns (must have text after number pattern)
        for pattern in self.SECTION_PATTERNS:
            if re.match(pattern, line):
                return HeadingLevel.SECTION, "section"

        # Check for ALL-CAPS lines (but not too short or too long)
        if (
            self.ALL_CAPS_MIN_LENGTH <= len(line) <= self.ALL_CAPS_MAX_LENGTH
            and line.isupper()
            and not line.isdigit()
        ):
            return HeadingLevel.SECTION, "all_caps"

        # Short lines starting with digit (but not 1.1, 2.1 patterns) - likely page numbers
        # These should NOT be headings
        stripped = line.strip()
        if stripped and stripped[0].isdigit():
            # If it's just a number or short digit sequence, it's NOT a heading
            if len(stripped) < 5 and "." not in stripped:
                return 0, "none"

        # Default: NOT a heading (it's paragraph content)
        return 0, "none"

    def _fallback_chunk(self, text: str, pages: List[PageContent]) -> List[TextChunk]:
        """
        Fallback chunking when no headings detected.
        Split by paragraphs based on blank lines.

        Args:
            text: Full text
            pages: Page info

        Returns:
            List of TextChunks with chapter-level headings
        """
        # Split by double newlines (paragraphs)
        paragraphs = self.PARAGRAPH_SPLIT.split(text)

        chunks = []
        current_level = HeadingLevel.CHAPTER
        chapter_num = 0

        for para in paragraphs:
            para = para.strip()
            if not para or len(para) < self._min_chunk_size:
                continue

            chapter_num += 1
            chunk = TextChunk(
                title=f"Section {chapter_num}",
                level=current_level,
                content=para,
                page_start=1,
                page_end=len(pages),
            )
            chunks.append(chunk)

        return chunks

    def _build_page_map(self, pages: List[PageContent]) -> dict:
        """
        Build a mapping of text position to page number.
        Simplified version - returns empty dict.
        """
        return {}
