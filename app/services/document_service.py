"""Document service for importing and managing documents"""

from pathlib import Path
from typing import AsyncIterator, List, Optional, Protocol

from arks.index.node import Node

from app.models.document import Document, DocumentFormat, DocumentStatus
from app.parsers.base import BaseParser, ParserFactory
from app.storage.database import Database, get_db
from app.storage.document_store import DocumentStore
from app_config import config


class DocumentService:
    """
    Service for document import and management.

    Handles the full pipeline:
    1. Validate and save uploaded file
    2. Parse document to Node tree
    3. Index nodes in the store
    4. Update document status
    """

    def __init__(
        self,
        db: Database | None = None,
        index_store: Optional["IndexStore"] = None,
    ):
        """
        Initialize document service.

        Args:
            db: Database instance
            index_store: Optional IndexStore for indexing nodes
        """
        self.db = db or get_db()
        self.store = DocumentStore(self.db)
        self.index_store = index_store

    def import_document(
        self,
        file_path: str,
        title: str | None = None,
        author: str | None = None,
    ) -> Document:
        """
        Import a document file.

        Args:
            file_path: Path to the uploaded file
            title: Optional title (auto-extracted if not provided)
            author: Optional author

        Returns:
            Created Document
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        # Determine format
        ext = path.suffix.lower().lstrip(".")
        try:
            doc_format = DocumentFormat(ext)
        except ValueError:
            raise ValueError(f"Unsupported format: {ext}")

        # Create document
        document = Document(
            title=title or path.stem,
            author=author,
            format=doc_format,
            file_path=str(file_path),
            status=DocumentStatus.PROCESSING,
        )

        self.store.create(document)

        try:
            # Parse the document
            parser = ParserFactory.get_parser(str(file_path))
            nodes = parser.parse(str(file_path))

            # Update document with stats
            document.node_count = len(nodes)
            document.total_chars = sum(len(n.content or "") for n in nodes)
            document.status = DocumentStatus.INDEXED

            # Index nodes if store is available
            if self.index_store:
                self.index_store.add_nodes(nodes)

        except Exception as e:
            document.status = DocumentStatus.FAILED
            document.error_message = str(e)
            raise

        finally:
            self.store.update(document)

        return document

    async def import_document_streaming(
        self,
        file_path: str,
        title: str | None = None,
        author: str | None = None,
    ) -> Document:
        """
        Import a document using streaming for large files.

        Args:
            file_path: Path to the uploaded file
            title: Optional title
            author: Optional author

        Returns:
            Created Document
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        # Determine format
        ext = path.suffix.lower().lstrip(".")
        try:
            doc_format = DocumentFormat(ext)
        except ValueError:
            raise ValueError(f"Unsupported format: {ext}")

        # Create document
        document = Document(
            title=title or path.stem,
            author=author,
            format=doc_format,
            file_path=str(file_path),
            status=DocumentStatus.PROCESSING,
        )

        self.store.create(document)

        try:
            # Get parser
            parser = ParserFactory.get_parser(str(file_path))

            # Stream parse in chunks
            total_nodes = 0
            total_chars = 0

            async for node_batch in self._stream_parse(parser, str(file_path)):
                total_nodes += len(node_batch)
                total_chars += sum(len(n.content or "") for n in node_batch)

                # Index batch
                if self.index_store:
                    self.index_store.add_nodes(node_batch)

                # Update progress
                document.node_count = total_nodes
                document.total_chars = total_chars
                self.store.update(document)

            document.status = DocumentStatus.INDEXED

        except Exception as e:
            document.status = DocumentStatus.FAILED
            document.error_message = str(e)
            raise

        finally:
            self.store.update(document)

        return document

    async def _stream_parse(
        self,
        parser: BaseParser,
        file_path: str,
    ) -> AsyncIterator[List[Node]]:
        """Stream parse using the parser's streaming method."""
        # Check file size
        file_size_mb = Path(file_path).stat().st_size / (1024 * 1024)

        if file_size_mb > config.upload.chunk_size_for_streaming_mb:
            # Use streaming for large files
            for batch in parser.parse_streaming(file_path):
                yield batch
        else:
            # Small file, parse all at once
            nodes = parser.parse(file_path)
            yield nodes

    def get_document(self, document_id: str) -> Optional[Document]:
        """Get a document by ID."""
        return self.store.get(document_id)

    def list_documents(
        self,
        status: Optional[DocumentStatus] = None,
        format: Optional[DocumentFormat] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Document]:
        """List documents with filtering."""
        return self.store.list(status=status, format=format, limit=limit, offset=offset)

    def delete_document(self, document_id: str) -> bool:
        """
        Delete a document and its indexed nodes.

        Args:
            document_id: Document ID

        Returns:
            True if deleted
        """
        document = self.store.get(document_id)
        if not document:
            return False

        # Remove from index store
        if self.index_store and document.file_path:
            source = Path(document.file_path).stem
            self.index_store.remove_by_source(source)

        # Delete from database
        return self.store.delete(document_id)

    def update_document(
        self,
        document_id: str,
        title: str | None = None,
        author: str | None = None,
        metadata: dict | None = None,
    ) -> Optional[Document]:
        """
        Update document metadata.

        Args:
            document_id: Document ID
            title: New title
            author: New author
            metadata: New metadata

        Returns:
            Updated document
        """
        document = self.store.get(document_id)
        if not document:
            return None

        if title is not None:
            document.title = title
        if author is not None:
            document.author = author
        if metadata is not None:
            document.metadata.update(metadata)

        return self.store.update(document)

    @staticmethod
    def save_uploaded_file(uploaded_file, destination: str | None = None) -> str:
        """
        Save an uploaded file to the documents directory.

        Args:
            uploaded_file: Streamlit UploadedFile or similar
            destination: Optional destination path

        Returns:
            Path to saved file
        """
        import os

        if destination is None:
            os.makedirs(config.storage.documents_dir, exist_ok=True)
            destination = os.path.join(config.storage.documents_dir, uploaded_file.name)

        # Save the file
        with open(destination, "wb") as f:
            f.write(uploaded_file.getbuffer())

        return destination

    @staticmethod
    def validate_file(uploaded_file) -> tuple[bool, str]:
        """
        Validate an uploaded file.

        Args:
            uploaded_file: Streamlit UploadedFile or similar

        Returns:
            Tuple of (is_valid, error_message)
        """

        # Check extension
        ext = uploaded_file.name.rsplit(".", 1)[-1].lower()
        if ext not in config.upload.allowed_extensions:
            return (
                False,
                f"Unsupported file type: {ext}. Allowed: {', '.join(config.upload.allowed_extensions)}",
            )

        # Check size
        size_mb = len(uploaded_file.getbuffer()) / (1024 * 1024)
        if size_mb > config.upload.max_file_size_mb:
            return (
                False,
                f"File too large: {size_mb:.1f}MB. Max: {config.upload.max_file_size_mb}MB",
            )

        return True, ""


class IndexStore(Protocol):
    """Protocol for index stores."""

    def add_nodes(self, nodes: List[Node]) -> None: ...
    def remove_by_source(self, source: str) -> int: ...
