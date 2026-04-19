"""Document format parsers"""

from app.parsers.base import BaseParser, ParserFactory, ParseResult, ParsedPage
from app.parsers.pdf_parser import PDFParser
from app.parsers.epub_parser import EPUBParser
from app.parsers.txt_parser import TXTParser

__all__ = [
    "BaseParser",
    "ParserFactory",
    "ParseResult",
    "ParsedPage",
    "PDFParser",
    "EPUBParser",
    "TXTParser",
]
