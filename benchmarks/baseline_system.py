"""Dataset-specific baseline system adapters for public benchmark runs."""

from __future__ import annotations

import hashlib
import pickle
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

import json

import numpy as np
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer

from arks.benchmark.types import BenchmarkDataset, CorpusDocument
from arks.eval import EvalExample
from arks.index.node import Node


DEFAULT_CACHE_DIR = Path("benchmarks/cache")
DEFAULT_EMBEDDING_MODEL = "all-MiniLM-L6-v2"
LARGE_RETRIEVAL_DATASETS = {
    "beir_hotpotqa_en",
    "miracl_zh",
    "dureader_retrieval_zh",
}


class ApiBudget:
    """Track billable API usage when a baseline is backed by remote services."""

    def __init__(self, max_calls: Optional[int] = None):
        self._max_calls = max_calls
        self._used_calls = 0

    @property
    def used_calls(self) -> int:
        return self._used_calls

    def record(self, calls: int = 1) -> None:
        if calls <= 0:
            return
        next_total = self._used_calls + calls
        if self._max_calls is not None and next_total > self._max_calls:
            raise RuntimeError(
                f"max API calls exceeded: requested {next_total}, budget is {self._max_calls}"
            )
        self._used_calls = next_total

    def snapshot(self) -> Dict[str, Optional[int]]:
        return {
            "max_calls": self._max_calls,
            "used_calls": self._used_calls,
            "remaining_calls": None
            if self._max_calls is None
            else max(self._max_calls - self._used_calls, 0),
        }


class BM25Retriever:
    """Lightweight BM25 retriever for small local benchmark corpora."""

    WORD_RE = re.compile(r"[a-z0-9_]+", re.IGNORECASE)

    def __init__(self, nodes: List[Node], tokenized_corpus: List[List[str]]):
        self._nodes = list(nodes)
        self._tokenized_corpus = [list(tokens) for tokens in tokenized_corpus]
        self._bm25 = BM25Okapi(self._tokenized_corpus)

    @classmethod
    def from_corpus(cls, corpus: List[CorpusDocument]) -> "BM25Retriever":
        nodes = [
            Node(
                id=document.doc_id,
                title=document.title,
                summary=document.text[:200],
                content=document.text,
                metadata=dict(document.metadata),
            )
            for document in corpus
        ]
        tokenized_corpus = [cls._tokenize_text(cls._build_search_text(node)) for node in nodes]
        return cls(nodes, tokenized_corpus)

    @classmethod
    def from_payload(cls, payload: Dict[str, Any]) -> "BM25Retriever":
        nodes = [Node.from_dict(item) for item in payload["nodes"]]
        tokenized_corpus = [
            [str(token) for token in tokens]
            for tokens in payload["tokenized_corpus"]
        ]
        return cls(nodes, tokenized_corpus)

    def to_payload(self) -> Dict[str, Any]:
        return {
            "nodes": [node.to_dict() for node in self._nodes],
            "tokenized_corpus": self._tokenized_corpus,
        }

    def retrieve(self, query: str, top_k: int = 10) -> List[Node]:
        query_tokens = self._tokenize_text(query)
        if not query_tokens:
            return []

        scores = self._bm25.get_scores(query_tokens)
        ranked = sorted(
            enumerate(scores),
            key=lambda item: item[1],
            reverse=True,
        )

        results: List[Node] = []
        for index, score in ranked:
            if score <= 0:
                continue
            results.append(self._nodes[index])
            if len(results) >= top_k:
                break
        return results

    @classmethod
    def _build_search_text(cls, node: Node) -> str:
        """Build search text for BM25.
        
        Optimized for BGE-large + hybrid retrieval:
        - title: 1x (reduced from 2x to improve recall@1 without over-weighting)
        - summary: full content preserved
        - content: full content preserved for deep semantic matching
        """
        parts = [
            node.title,
            node.summary,
            node.content or "",
        ]
        return " ".join(part for part in parts if part).strip()

    @classmethod
    def _normalize_text(cls, text: str) -> str:
        normalized = unicodedata.normalize("NFKC", text or "").lower()
        return re.sub(r"\s+", " ", normalized).strip()

    @classmethod
    def _tokenize_text(cls, text: str) -> List[str]:
        normalized = cls._normalize_text(text)
        if not normalized:
            return []

        tokens: List[str] = []
        tokens.extend(match.group(0) for match in cls.WORD_RE.finditer(normalized))

        cjk_chars = [char for char in normalized if cls._is_cjk(char)]
        tokens.extend(cjk_chars)
        tokens.extend(
            cjk_chars[index] + cjk_chars[index + 1]
            for index in range(len(cjk_chars) - 1)
        )

        if not tokens:
            tokens = normalized.split()
        return tokens

    @staticmethod
    def _is_cjk(char: str) -> bool:
        codepoint = ord(char)
        return (
            0x4E00 <= codepoint <= 0x9FFF
            or 0x3400 <= codepoint <= 0x4DBF
            or 0x3040 <= codepoint <= 0x30FF
            or 0xAC00 <= codepoint <= 0xD7AF
        )


class SentenceEmbeddingRetriever:
    """Semantic retriever using pre-computed sentence embeddings with cosine similarity."""

    def __init__(
        self,
        nodes: List[Node],
        embeddings: np.ndarray,
        encoder: "SentenceTransformer",
    ):
        self._nodes = list(nodes)
        self._embeddings = embeddings
        self._encoder = encoder
        # Normalize embeddings for fast cosine similarity via dot product
        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1, norms)
        self._normalized = embeddings / norms

    @classmethod
    def from_corpus(
        cls,
        corpus: List[CorpusDocument],
        model_name: str = DEFAULT_EMBEDDING_MODEL,
        cache_dir: Path = DEFAULT_CACHE_DIR,
        force_rebuild: bool = False,
        dataset_name: str = "unknown",
    ) -> "SentenceEmbeddingRetriever":
        nodes = [
            Node(
                id=document.doc_id,
                title=document.title,
                summary=document.text[:200],
                content=document.text,
                metadata=dict(document.metadata),
            )
            for document in corpus
        ]

        emb_cache = cache_dir / "embeddings" / dataset_name / model_name
        emb_cache.mkdir(parents=True, exist_ok=True)

        if not force_rebuild and (emb_cache / "corpus_emb.npy").exists():
            embeddings = np.load(emb_cache / "corpus_emb.npy")
        else:
            encoder = SentenceTransformer(model_name)
            texts = [cls._build_text(node) for node in nodes]
            # Encode in batches to avoid OOM
            embeddings = encoder.encode(
                texts,
                batch_size=64,
                show_progress_bar=True,
                convert_to_numpy=True,
            )
            np.save(emb_cache / "corpus_emb.npy", embeddings)
            with (emb_cache / "meta.json").open("w", encoding="utf-8") as f:
                json.dump(
                    {
                        "model": model_name,
                        "dimension": int(embeddings.shape[1]),
                        "num_docs": len(embeddings),
                        "version": 1,
                    },
                    f,
                )

        encoder = SentenceTransformer(model_name)
        return cls(nodes, embeddings, encoder)

    def retrieve(self, query: str, top_k: int = 10) -> List[Node]:
        query_emb = self._encoder.encode(query, convert_to_numpy=True)
        # Cosine similarity = dot product on normalized vectors
        query_norm = query_emb / (np.linalg.norm(query_emb) + 1e-8)
        scores = self._normalized @ query_norm
        top_indices = np.argsort(scores)[::-1][:top_k]
        return [self._nodes[i] for i in top_indices]

    @classmethod
    def _build_text(cls, node: Node) -> str:
        """Build text for sentence embedding (BGE-large optimized).
        
        BGE-large efficiency improvements:
        1. title: 1x only (vs 2x) - BGE understands structural importance without repetition
        2. summary: full preservation
        3. content: smart truncation to stay within 512-token limit while preserving key info
           - Keeps first 250 chars (intro/context) + ellipsis + last 250 chars (conclusion)
           - Avoids information loss in very long documents
        """
        title = (node.title or "").strip()
        summary = (node.summary or "").strip()
        content = (node.content or "").strip()
        
        # Smart truncation: preserve first and last parts of content
        max_content_len = 500
        if len(content) > max_content_len:
            mid_point = max_content_len // 2
            content = content[:mid_point] + " [...] " + content[-mid_point:]
        
        parts = [title, summary, content]
        return " ".join(p for p in parts if p).strip()


class HybridRetrieverForBaseline:
    """Lightweight RRF fusion of two retrievers for benchmark use."""

    def __init__(
        self,
        retriever_a,
        retriever_b,
        rrf_k: int = 60,
    ):
        self._a = retriever_a
        self._b = retriever_b
        self._rrf_k = rrf_k

    def retrieve(self, query: str, top_k: int = 10) -> List[Node]:
        results_a = self._a.retrieve(query, top_k * 2)
        results_b = self._b.retrieve(query, top_k * 2)
        fused_ids = self._rrf_fuse(results_a, results_b)
        id_to_node = {n.id: n for n in results_a + results_b}
        return [id_to_node[nid] for nid in fused_ids if nid in id_to_node][:top_k]

    def _rrf_fuse(self, a: List[Node], b: List[Node]) -> List[str]:
        scores: Dict[str, float] = {}
        for rank, node in enumerate(a):
            scores[node.id] = scores.get(node.id, 0) + 1 / (self._rrf_k + rank + 1)
        for rank, node in enumerate(b):
            scores[node.id] = scores.get(node.id, 0) + 1 / (self._rrf_k + rank + 1)
        return sorted(scores.keys(), key=lambda nid: scores[nid], reverse=True)


class QasperAnswerRunner:
    """Return safe title-plus-abstract context for QASPER smoke tests."""

    def __call__(self, example: EvalExample) -> str:
        title = str(example.metadata.get("title", "")).strip()
        abstract = str(example.metadata.get("abstract", "")).strip()
        return "\n".join(part for part in (title, abstract) if part)


class LongBenchAnswerRunner:
    """Return the provided context verbatim as a lower-bound answer baseline."""

    def __call__(self, example: EvalExample) -> str:
        return str(example.metadata.get("context", ""))


class BaselineSystemAdapter:
    """Baseline wiring for the bilingual public benchmark suite.

    Supports three retrieval strategies:
      - "bm25": lexical BM25 only
      - "semantic": sentence embedding only
      - "hybrid": RRF fusion of BM25 + semantic (default for scifact)
    """

    def __init__(
        self,
        *,
        cache_dir: str | Path = DEFAULT_CACHE_DIR,
        reuse_index: bool = True,
        rebuild_index: bool = False,
        max_api_calls: Optional[int] = None,
        strategy: str = "hybrid",
        embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    ):
        self._cache_dir = Path(cache_dir)
        self._reuse_index = reuse_index
        self._rebuild_index = rebuild_index
        self._strategy = strategy
        self._embedding_model = embedding_model
        self._budget = ApiBudget(max_calls=max_api_calls)
        self._retrievers: Dict[str, Any] = {}  # BM25Retriever | SentenceEmbeddingRetriever | HybridRetrieverForBaseline
        self._answer_runners: Dict[str, Any] = {
            "qasper_en": QasperAnswerRunner(),
            "longbench_multifieldqa_zh": LongBenchAnswerRunner(),
        }

    @property
    def cache_dir(self) -> Path:
        return self._cache_dir

    @property
    def strategy(self) -> str:
        return self._strategy

    def api_budget_snapshot(self) -> Dict[str, Optional[int]]:
        return self._budget.snapshot()

    def prepare_dataset(self, dataset: BenchmarkDataset) -> Any:
        if dataset.name in LARGE_RETRIEVAL_DATASETS:
            raise NotImplementedError(
                f"{dataset.name} is too large for the in-memory baseline. Use dry-run mode."
            )
        if dataset.name == "beir_scifact_en":
            self._retrievers[dataset.name] = self._build_scifact_retriever(dataset)
        return None

    def get_retriever(self, dataset: BenchmarkDataset) -> Any:
        if dataset.name in LARGE_RETRIEVAL_DATASETS:
            raise NotImplementedError(
                f"{dataset.name} does not support full evaluation in the public baseline CLI."
            )
        if dataset.name == "beir_scifact_en":
            return self._retrievers.get(dataset.name)
        return None

    def get_answer_runner(self, dataset: BenchmarkDataset) -> Any:
        if dataset.name in LARGE_RETRIEVAL_DATASETS:
            raise NotImplementedError(
                f"{dataset.name} does not support answer execution in the public baseline CLI."
            )
        return self._answer_runners.get(dataset.name)

    def _build_scifact_retriever(self, dataset: BenchmarkDataset) -> Any:
        strategy = self._strategy
        bm25 = self._load_or_build_scifact_bm25(dataset)
        if strategy == "bm25":
            return bm25
        if strategy == "semantic":
            return self._load_or_build_scifact_semantic(dataset)
        # hybrid (default)
        semantic = self._load_or_build_scifact_semantic(dataset)
        return HybridRetrieverForBaseline(
            retriever_a=bm25,
            retriever_b=semantic,
            rrf_k=60,
        )

    def _load_or_build_scifact_bm25(self, dataset: BenchmarkDataset) -> BM25Retriever:
        cache_path = self._index_cache_path(dataset, "bm25")
        if self._reuse_index and not self._rebuild_index and cache_path.exists():
            with cache_path.open("rb") as handle:
                return BM25Retriever.from_payload(pickle.load(handle))

        retriever = BM25Retriever.from_corpus(dataset.corpus)
        if self._reuse_index or self._rebuild_index:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            with cache_path.open("wb") as handle:
                pickle.dump(retriever.to_payload(), handle)
        return retriever

    def _load_or_build_scifact_semantic(
        self, dataset: BenchmarkDataset
    ) -> SentenceEmbeddingRetriever:
        return SentenceEmbeddingRetriever.from_corpus(
            corpus=dataset.corpus,
            model_name=self._embedding_model,
            cache_dir=self._cache_dir,
            force_rebuild=self._rebuild_index,
            dataset_name=dataset.name,
        )

    def _index_cache_path(self, dataset: BenchmarkDataset, prefix: str) -> Path:
        signature = hashlib.sha1(
            (
                f"{dataset.name}:{len(dataset.corpus)}:"
                f"{sum(len(document.text) + len(document.title) for document in dataset.corpus)}"
            ).encode("utf-8")
        ).hexdigest()[:12]
        return self._cache_dir / "indices" / dataset.name / f"{prefix}-{signature}.pkl"
