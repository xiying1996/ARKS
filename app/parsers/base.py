"""Base parser interface and factory"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Generator, List

from arks.index.node import Node


@dataclass
class ParsedPage:
    """A single parsed page/section of a document."""

    page_num: int
    title: str
    content: str
    metadata: dict


@dataclass
class ParseResult:
    """Result of parsing a document."""

    title: str
    author: str | None
    pages: List[ParsedPage]
    metadata: dict


class BaseParser(ABC):
    """Abstract interface for document parsers."""

    @property
    @abstractmethod
    def supported_extensions(self) -> List[str]:
        """List of file extensions this parser supports (lowercase)."""
        pass

    @property
    def supported_mime_types(self) -> List[str]:
        """List of MIME types this parser supports."""
        return []

    @abstractmethod
    def parse(self, file_path: str) -> List[Node]:
        """
        Parse a document file and return a list of Nodes.

        Args:
            file_path: Path to the document file

        Returns:
            List of Node objects forming a tree structure
        """
        pass

    def parse_streaming(self, file_path: str) -> Generator[List[Node], None, None]:
        """
        Stream parse a document in chunks for large files.

        Default implementation yields the full result as a single chunk.
        Override for memory-efficient streaming of large files.

        Args:
            file_path: Path to the document file

        Yields:
            Lists of Node objects in chunks
        """
        yield self.parse(file_path)


class ParserFactory:
    """Factory for creating appropriate parsers."""

    _parsers: List[BaseParser] = []
    _extension_map: dict[str, BaseParser] = {}
    # Allowed base directories for file access (prevent path traversal)
    _allowed_dirs: List[Path] = []

    @classmethod
    def set_allowed_dirs(cls, directories: List[str]) -> None:
        """Set allowed base directories. Must be called before parsing."""
        cls._allowed_dirs = [Path(d).resolve() for d in directories]

    @classmethod
    def _validate_path(cls, file_path: str) -> Path:
        """Validate file path is within allowed directories (prevents path traversal)."""
        resolved = Path(file_path).resolve()
        if not any(resolved.is_relative_to(d) for d in cls._allowed_dirs):
            raise ValueError(
                f"Access denied: '{file_path}' is outside allowed directories. "
                f"Allowed: {[str(d) for d in cls._allowed_dirs]}"
            )
        return resolved

    @classmethod
    def register(cls, parser: BaseParser) -> None:
        """Register a parser."""
        cls._parsers.append(parser)
        for ext in parser.supported_extensions:
            cls._extension_map[ext.lower()] = parser

    @classmethod
    def get_parser(cls, file_path: str) -> BaseParser:
        """Get appropriate parser for a file based on extension."""
        cls._validate_path(file_path)  # Security: prevent path traversal
        ext = file_path.rsplit(".", 1)[-1].lower()
        parser = cls._extension_map.get(ext)
        if parser is None:
            supported = ", ".join(cls._extension_map.keys())
            raise ValueError(f"No parser for extension '{ext}'. Supported: {supported}")
        return parser

    @classmethod
    def parse(cls, file_path: str) -> List[Node]:
        """Parse a file using the appropriate parser."""
        cls._validate_path(file_path)  # Security: prevent path traversal
        return cls.get_parser(file_path).parse(file_path)

    @classmethod
    def is_supported(cls, file_path: str) -> bool:
        """Check if a file type is supported."""
        cls._validate_path(file_path)  # Security: validate before check
        ext = file_path.rsplit(".", 1)[-1].lower()
        return ext in cls._extension_map

    @classmethod
    def supported_extensions(cls) -> List[str]:
        """Get list of all supported extensions."""
        return list(cls._extension_map.keys())
