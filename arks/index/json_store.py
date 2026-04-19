"""JSON-based index store with multilingual lexical and vector retrieval."""

import json
import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional

from rank_bm25 import BM25Okapi
from sklearn.feature_extraction.text import TfidfVectorizer

from arks.index.node import Node
from arks.index.store import IndexStore


class JSONIndexStore(IndexStore):
    """
    JSON file-based index store with production-style hybrid retrieval.

    Features:
    - BM25 lexical search over multiple weighted fields
    - Multilingual tokenization for Chinese and English text
    - TF-IDF char-ngram vector search as a local semantic fallback
    """

    WORD_RE = re.compile(r"[a-z0-9_]+", re.IGNORECASE)

    def __init__(self, json_path: str):
        """
        Initialize the JSON index store.

        Args:
            json_path: Path to the JSON index file
        """
        self._json_path = Path(json_path)
        self._node_map: Dict[str, Node] = {}
        self._root_ids: List[str] = []
        self._parent_map: Dict[str, str] = {}
        self._bm25: Optional[BM25Okapi] = None
        self._vectorizer: Optional[TfidfVectorizer] = None
        self._embedding_matrix = None
        self._corpus_ids: List[str] = []
        self._search_texts: Dict[str, str] = {}

        self._load()
        self._init_indices()

    def _load(self) -> None:
        """Load index from JSON file."""
        with open(self._json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        if "nodes" in data:
            nodes_data = data["nodes"]
            root_id = data.get("root_id")
        elif isinstance(data, list):
            nodes_data = data
            root_id = None
        else:
            raise ValueError(f"Unsupported JSON format in {self._json_path}")

        for node_data in nodes_data:
            node = Node.from_dict(node_data)
            self._node_map[node.id] = node

            for child_id in node.children_ids:
                self._parent_map[child_id] = node.id

        if root_id:
            self._root_ids = [root_id]
        else:
            self._root_ids = [
                node_id for node_id in self._node_map if node_id not in self._parent_map
            ]

    def _init_indices(self) -> None:
        """Initialize lexical and vector indices."""
        if not self._node_map:
            return

        self._corpus_ids = list(self._node_map.keys())
        self._search_texts = {
            node_id: self._build_search_text(self._node_map[node_id])
            for node_id in self._corpus_ids
        }

        tokenized_corpus = [
            self._tokenize_text(self._search_texts[node_id]) for node_id in self._corpus_ids
        ]
        self._bm25 = BM25Okapi(tokenized_corpus)

        corpus = [self._search_texts[node_id] for node_id in self._corpus_ids]
        self._vectorizer = TfidfVectorizer(
            analyzer="char",
            ngram_range=(2, 4),
            lowercase=True,
            sublinear_tf=True,
        )
        self._embedding_matrix = self._vectorizer.fit_transform(corpus)

    def _build_search_text(self, node: Node) -> str:
        """Build weighted search text from multiple node fields."""
        keywords = " ".join(str(keyword) for keyword in node.keywords)
        content = node.content or ""

        parts = [
            node.title,
            node.title,
            node.summary,
            node.summary,
            keywords,
            keywords,
            content[:3000],
        ]
        return " ".join(part for part in parts if part).strip()

    def _normalize_text(self, text: str) -> str:
        """Normalize text for stable multilingual indexing."""
        normalized = unicodedata.normalize("NFKC", text or "").lower()
        normalized = re.sub(r"\s+", " ", normalized).strip()
        return normalized

    def _tokenize_text(self, text: str) -> List[str]:
        """Tokenize English words and CJK characters/bigrams."""
        normalized = self._normalize_text(text)
        if not normalized:
            return []

        tokens: List[str] = []
        tokens.extend(match.group(0) for match in self.WORD_RE.finditer(normalized))

        cjk_chars = [char for char in normalized if self._is_cjk(char)]
        tokens.extend(cjk_chars)
        tokens.extend(cjk_chars[idx] + cjk_chars[idx + 1] for idx in range(len(cjk_chars) - 1))

        if not tokens:
            tokens = normalized.split()

        return tokens

    def _is_cjk(self, char: str) -> bool:
        """Return whether a character belongs to common CJK blocks."""
        codepoint = ord(char)
        return (
            0x4E00 <= codepoint <= 0x9FFF
            or 0x3400 <= codepoint <= 0x4DBF
            or 0x3040 <= codepoint <= 0x30FF
            or 0xAC00 <= codepoint <= 0xD7AF
        )

    def _field_boost(self, node: Node, query: str, query_tokens: List[str]) -> float:
        """Boost exact and field-aware matches for precision."""
        query_normalized = self._normalize_text(query)
        title = self._normalize_text(node.title)
        summary = self._normalize_text(node.summary)
        content = self._normalize_text(node.content or "")
        keywords = [self._normalize_text(str(keyword)) for keyword in node.keywords]

        score = 0.0

        if query_normalized and query_normalized in title:
            score += 3.0
        if query_normalized and query_normalized in summary:
            score += 2.0
        if query_normalized and query_normalized in content:
            score += 1.0

        for token in query_tokens:
            if token in title:
                score += 0.8
            if token in summary:
                score += 0.5
            if token in content:
                score += 0.2
            if any(token in keyword for keyword in keywords):
                score += 1.0

        return score

    def get_node(self, node_id: str) -> Optional[Node]:
        """Retrieve a single node by ID."""
        return self._node_map.get(node_id)

    def get_children(self, node_id: str) -> List[Node]:
        """Return children nodes."""
        node = self.get_node(node_id)
        if not node:
            return []
        return [child for cid in node.children_ids if (child := self.get_node(cid)) is not None]

    def get_root_nodes(self) -> List[Node]:
        """Return root nodes."""
        return [node for rid in self._root_ids if (node := self.get_node(rid)) is not None]

    def get_all_nodes(self) -> List[Node]:
        """Return all nodes."""
        return list(self._node_map.values())

    def search_nodes(self, query: str, top_k: int = 5) -> List[Node]:
        """
        BM25 search over weighted node text.

        Args:
            query: Search query
            top_k: Maximum number of results

        Returns:
            List of top-k matching nodes sorted by relevance
        """
        if not self._bm25:
            return []

        query_tokens = self._tokenize_text(query)
        if not query_tokens:
            return []

        scores = self._bm25.get_scores(query_tokens)
        indexed_scores = list(enumerate(scores))
        sorted_scores = sorted(indexed_scores, key=lambda item: item[1], reverse=True)

        results: List[tuple[float, Node]] = []
        for idx, base_score in sorted_scores[: top_k * 4]:
            if idx >= len(self._corpus_ids):
                continue

            node = self._node_map[self._corpus_ids[idx]]
            score = float(base_score) + self._field_boost(node, query, query_tokens)
            if score <= 0:
                continue

            results.append((score, node))

        deduped = self._dedupe_ranked_nodes(results)
        return [node for _, node in deduped[:top_k]]

    def search_embeddings(self, query: str, top_k: int = 5) -> List[Node]:
        """
        TF-IDF char-ngram vector search.

        Args:
            query: Search query
            top_k: Maximum number of results

        Returns:
            List of top-k matching nodes sorted by cosine similarity
        """
        if self._vectorizer is None or self._embedding_matrix is None:
            return []

        normalized_query = self._normalize_text(query)
        if not normalized_query:
            return []

        query_vec = self._vectorizer.transform([normalized_query])
        scores = (self._embedding_matrix @ query_vec.T).toarray().ravel()
        indexed_scores = list(enumerate(scores))
        sorted_scores = sorted(indexed_scores, key=lambda item: item[1], reverse=True)

        results: List[tuple[float, Node]] = []
        for idx, score in sorted_scores[: top_k * 4]:
            if idx >= len(self._corpus_ids) or score <= 0:
                continue
            node = self._node_map[self._corpus_ids[idx]]
            results.append((float(score), node))

        deduped = self._dedupe_ranked_nodes(results)
        return [node for _, node in deduped[:top_k]]

    def _dedupe_ranked_nodes(
        self,
        ranked_nodes: List[tuple[float, Node]],
    ) -> List[tuple[float, Node]]:
        """Deduplicate ranked nodes while preserving the best score."""
        deduped: Dict[str, tuple[float, Node]] = {}
        for score, node in ranked_nodes:
            previous = deduped.get(node.id)
            if previous is None or score > previous[0]:
                deduped[node.id] = (score, node)

        return sorted(deduped.values(), key=lambda item: item[0], reverse=True)

    def health_snapshot(self) -> Dict[str, float]:
        """Return static index health metrics for maintenance dashboards."""
        node_count = len(self._node_map)
        if node_count == 0:
            return {
                "node_count": 0.0,
                "root_count": 0.0,
                "content_node_ratio": 0.0,
                "summary_node_ratio": 0.0,
                "avg_children_per_node": 0.0,
                "duplicate_text_ratio": 0.0,
                "lexical_ready": 0.0,
                "vector_ready": 0.0,
            }

        nodes = list(self._node_map.values())
        content_nodes = sum(1 for node in nodes if node.content)
        summary_nodes = sum(1 for node in nodes if node.summary)
        avg_children = sum(len(node.children_ids) for node in nodes) / node_count
        normalized_texts = [
            self._normalize_text(self._build_search_text(node))
            for node in nodes
            if self._build_search_text(node)
        ]
        unique_texts = len(set(normalized_texts))
        duplicate_ratio = 1.0 - (unique_texts / len(normalized_texts)) if normalized_texts else 0.0

        return {
            "node_count": float(node_count),
            "root_count": float(len(self._root_ids)),
            "content_node_ratio": content_nodes / node_count,
            "summary_node_ratio": summary_nodes / node_count,
            "avg_children_per_node": avg_children,
            "duplicate_text_ratio": duplicate_ratio,
            "lexical_ready": 1.0 if self._bm25 is not None else 0.0,
            "vector_ready": 1.0 if self._embedding_matrix is not None else 0.0,
        }
