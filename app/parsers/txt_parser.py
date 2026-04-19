"""Plain text parser with simple paragraph chunking"""

import hashlib
import re
from pathlib import Path
from typing import List

from arks.index.node import Node

from app.parsers.base import BaseParser, ParserFactory


class TXTParser(BaseParser):
    """Parser for plain text files with simple paragraph chunking."""

    # Minimum paragraph length to be considered a paragraph
    MIN_PARAGRAPH_LENGTH = 50

    @property
    def supported_extensions(self) -> List[str]:
        return ["txt", "md", "markdown"]

    def parse(self, file_path: str) -> List[Node]:
        """
        Parse a text file and return Node tree.

        Args:
            file_path: Path to the text file

        Returns:
            List of Node objects forming a tree structure
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Text file not found: {file_path}")

        source = path.stem

        # Read file content
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()

        # Detect title from first line if it looks like a title
        lines = content.split("\n")
        title = source
        body_lines = lines

        if lines and self._looks_like_title(lines[0]):
            title = lines[0].strip().strip("#").strip()
            body_lines = lines[1:]

        body = "\n".join(body_lines)

        # Split into paragraphs
        paragraphs = self._split_paragraphs(body)

        # Build Node tree
        nodes = self._build_tree(paragraphs, source, title)
        return nodes

    def parse_streaming(self, file_path: str):
        """
        Stream parse a text file in chunks.

        Yields batches of 1000 nodes at a time.
        """
        nodes = self.parse(file_path)
        for i in range(0, len(nodes), 1000):
            yield nodes[i : i + 1000]

    def _looks_like_title(self, line: str) -> bool:
        """Check if a line looks like a title."""
        stripped = line.strip()
        # Short line (less than 100 chars) that's not too long and is at the start
        if len(stripped) > 5 and len(stripped) < 100:
            # Check if it has title-like formatting (ALL CAPS, markdown header, etc.)
            if stripped.startswith("#") or stripped.isupper():
                return True
            # Check if it doesn't end with typical sentence punctuation
            if not stripped.endswith((".", ":", ";", "!", "?")):
                return True
        return False

    def _split_paragraphs(self, text: str) -> List[str]:
        """Split text into paragraphs."""
        # Normalize whitespace
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)

        # Split on double newlines or single newlines for long lines
        parts = re.split(r"\n\s*\n|\n(?=[A-Z][a-z]{{2,}}:) ", text)

        paragraphs = []
        current: list[str] = []

        for part in parts:
            part = part.strip()
            if not part:
                continue

            # If part is short, combine with current paragraph
            if len(part) < self.MIN_PARAGRAPH_LENGTH and current:
                current.append(part)
                continue

            # If current has content, save it
            if current:
                para = " ".join(current)
                if para.strip():
                    paragraphs.append(para.strip())
                current = []

            # If part is long, try to split it further
            if len(part) > 500:
                sub_parts = self._split_long_paragraph(part)
                paragraphs.extend(sub_parts)
            else:
                current.append(part)

        # Don't forget the last paragraph
        if current:
            para = " ".join(current)
            if para.strip():
                paragraphs.append(para.strip())

        return paragraphs

    def _split_long_paragraph(self, text: str) -> List[str]:
        """Split a long paragraph into smaller chunks."""
        # Try to split on sentence boundaries
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)

        paragraphs = []
        current: list[str] = []
        current_len = 0

        for sentence in sentences:
            if current_len + len(sentence) > 500 and current:
                paragraphs.append(" ".join(current))
                current = [sentence]
                current_len = len(sentence)
            else:
                current.append(sentence)
                current_len += len(sentence)

        if current:
            paragraphs.append(" ".join(current))

        return paragraphs if paragraphs else [text]

    def _build_tree(self, paragraphs: List[str], source: str, title: str) -> List[Node]:
        """Build a hierarchical Node tree from paragraphs."""
        # Create root node
        root_id = self._generate_id(f"{source}_root")
        root_node = Node(
            id=root_id,
            title=title,
            summary=f"Document: {title}",
            content=None,
            children_ids=[],
            metadata={"type": "document_root", "source": source},
            source_file=source,
        )

        all_nodes = [root_node]

        # Group paragraphs into sections (every 10 paragraphs)
        section_size = 10
        for i, para in enumerate(paragraphs):
            section_index = i // section_size
            para_index = i % section_size

            # Create section node if this is the first paragraph in a section
            if para_index == 0 and i > 0:
                section_id = self._generate_id(f"{source}_section_{section_index}")
                section_paragraphs = paragraphs[max(0, (section_index - 1) * section_size) : i]
                section_content = " ".join(section_paragraphs)
                section_summary = (
                    section_content[:150] + "..." if len(section_content) > 150 else section_content
                )

                section_node = Node(
                    id=section_id,
                    title=f"Section {section_index}",
                    summary=section_summary,
                    content=section_content,
                    children_ids=[],
                    metadata={"type": "section", "index": section_index},
                    source_file=source,
                )
                all_nodes.append(section_node)
                # Add to root's children
                root_node.children_ids.append(section_id)

            # Create paragraph node
            para_id = self._generate_id(f"{source}_para_{i}")
            summary = para[:100] + "..." if len(para) > 100 else para

            para_node = Node(
                id=para_id,
                title=f"Paragraph {i + 1}",
                summary=summary,
                content=para,
                children_ids=[],
                metadata={"type": "paragraph", "index": i},
                source_file=source,
            )
            all_nodes.append(para_node)

            # Add paragraph to root or current section
            section_index_for_para = i // section_size
            if section_index_for_para == 0:
                root_node.children_ids.append(para_id)
            else:
                # Find the section node and add as child
                section_id = self._generate_id(f"{source}_section_{section_index_for_para}")
                for node in all_nodes:
                    if node.id == section_id:
                        node.children_ids.append(para_id)
                        break

        return all_nodes

    def _generate_id(self, prefix: str) -> str:
        """Generate a unique ID from a prefix."""
        hash_suffix = hashlib.md5(prefix.encode()).hexdigest()[:8]
        safe_prefix = "".join(c if c.isalnum() else "_" for c in prefix)
        return f"{safe_prefix}_{hash_suffix}"


ParserFactory.register(TXTParser())
