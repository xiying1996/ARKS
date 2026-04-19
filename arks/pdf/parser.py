"""PDF text extraction with character normalization."""

import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import List

from pypdf import PdfReader

logger = logging.getLogger(__name__)


@dataclass
class PageContent:
    """Represents extracted content from a single PDF page."""

    page_num: int
    text: str
    fonts: List[str]  # font sizes and names for structure detection
    is_vertical: bool = False  # vertical text (common in CJK PDFs)


class PDFParser:
    """
    PDF text parser with normalization.

    Extracts text from PDF and normalizes characters:
    - Non-standard spaces → standard space
    - Control characters → removed
    - Multiple spaces → single space
    - Strip leading/trailing whitespace
    """

    # Non-standard space characters to normalize
    SPACE_CHARS = {
        "\u00a0",  # non-breaking space
        "\u2000",  # en quad
        "\u2001",  # em quad
        "\u2002",  # en space
        "\u2003",  # em space
        "\u2004",  # three-per-em space
        "\u2005",  # four-per-em space
        "\u2006",  # six-per-em space
        "\u2007",  # figure space
        "\u2008",  # punctuation space
        "\u2009",  # thin space
        "\u200a",  # hair space
        "\u200b",  # zero-width space
        "\u3000",  # ideographic space (CJK)
        "\u202f",  # narrow no-break space
        "\u205f",  # medium mathematical space
        "\u2060",  # word joiner
    }

    # Control characters to remove (except common ones)
    CONTROL_CHARS = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")

    def __init__(self):
        """Initialize PDF parser."""
        pass

    def parse(self, pdf_path: str) -> List[PageContent]:
        """
        Parse PDF and extract text from all pages.

        Args:
            pdf_path: Path to PDF file

        Returns:
            List of PageContent objects, one per page

        Raises:
            FileNotFoundError: If PDF file doesn't exist
            ValueError: If file is not a valid PDF
        """
        path = Path(pdf_path)
        if not path.exists():
            raise FileNotFoundError(f"PDF file not found: {pdf_path}")

        try:
            reader = PdfReader(pdf_path)
        except Exception as e:
            raise ValueError(f"Invalid PDF file: {pdf_path}, error: {e}")

        pages: List[PageContent] = []
        for page_num, page in enumerate(reader.pages, start=1):
            content = self._extract_page_content(page, page_num)
            pages.append(content)

        return pages

    def _extract_page_content(self, page, page_num: int) -> PageContent:
        """Extract text and font info from a single page."""
        # Get text with positioning info
        text = page.extract_text()

        # Try to detect vertical text (common in Asian language PDFs)
        is_vertical = self._detect_vertical_text(page)

        # Normalize the text
        normalized_text = self._normalize_text(text)

        return PageContent(
            page_num=page_num,
            text=normalized_text,
            fonts=self._get_page_fonts(page),
            is_vertical=is_vertical,
        )

    def _detect_vertical_text(self, page) -> bool:
        """Detect if page contains vertical text (common in CJK)."""
        try:
            # Check if any characters have vertical writing mode
            if hasattr(page, "get_text"):
                text = page.get_text()
                # CJK vertical text often contains specific unicode ranges
                for char in text:
                    cat = unicodedata.category(char)
                    if cat == "Lo" and "\u4e00" <= char <= "\u9fff":
                        return True  # Contains CJK unified ideographs
        except Exception as e:
            logger.debug(f"Vertical text detection failed: {e}")
        return False

    def _get_page_fonts(self, page) -> List[str]:
        """Get list of fonts used on the page."""
        fonts = []
        try:
            if "/Resources" in page and "/Font" in page["/Resources"]:
                font_dict = page["/Resources"]["/Font"]
                for key in font_dict.keys():
                    fonts.append(str(key))
        except Exception as e:
            logger.debug(f"Getting page fonts failed: {e}")
        return fonts

    def _normalize_text(self, text: str) -> str:
        """
        Normalize text by cleaning special characters.

        - Replace non-standard spaces with standard space
        - Remove control characters
        - Collapse multiple spaces to single space
        - Strip leading/trailing whitespace

        Args:
            text: Raw text from PDF

        Returns:
            Normalized text
        """
        if not text:
            return ""

        # Replace non-standard spaces with standard space
        for sp in self.SPACE_CHARS:
            text = text.replace(sp, " ")

        # Remove control characters
        text = self.CONTROL_CHARS.sub("", text)

        # Collapse multiple spaces
        text = re.sub(r" +", " ", text)

        # Normalize line breaks (keep single newlines for structure)
        text = re.sub(r"\n\s*\n", "\n\n", text)  # Collapse multiple blank lines
        text = re.sub(r" \n", "\n", text)  # Remove space before newline
        text = re.sub(r"\n ", "\n", text)  # Remove space after newline

        # Strip leading/trailing whitespace
        text = text.strip()

        return text

    def filter_header_footer(self, pages: List[PageContent]) -> List[PageContent]:
        """
        Filter common header/footer patterns from pages.

        Looks for repeated patterns at the start/end of pages.

        Args:
            pages: List of PageContent objects

        Returns:
            Filtered pages with header/footer potentially removed
        """
        if len(pages) < 2:
            return pages

        # Collect potential headers and footers
        first_lines = [p.text.split("\n")[0] if p.text else "" for p in pages]
        last_lines = [p.text.split("\n")[-1] if p.text else "" for p in pages]

        # Find common first/last lines (likely headers/footers)
        header_candidates = set()
        footer_candidates = set()

        for line in first_lines:
            if line and len(line) > 3:
                # Count occurrences
                count = sum(1 for ln in first_lines if ln == line)
                if count >= len(pages) * 0.5:  # Appears in >50% of pages
                    header_candidates.add(line)

        for line in last_lines:
            if line and len(line) > 3:
                count = sum(1 for ln in last_lines if ln == line)
                if count >= len(pages) * 0.5:
                    footer_candidates.add(line)

        # Filter these from pages
        filtered = []
        for page in pages:
            lines = page.text.split("\n")
            cleaned_lines = [
                ln for ln in lines if ln not in header_candidates and ln not in footer_candidates
            ]
            filtered.append(
                PageContent(
                    page_num=page.page_num,
                    text="\n".join(cleaned_lines),
                    fonts=page.fonts,
                    is_vertical=page.is_vertical,
                )
            )

        return filtered
