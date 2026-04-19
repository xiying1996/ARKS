"""Dataset adapters for different public benchmark formats."""

import json
from pathlib import Path
from typing import Any, Dict, List

from arks.benchmark.types import BenchmarkDataset, CorpusDocument, DatasetManifest
from arks.eval import EvalExample


class DatasetAdapter:
    """Base class for all dataset adapters."""

    def load(self, manifest: DatasetManifest) -> BenchmarkDataset:
        """Load a dataset and normalize it into the shared schema."""
        raise NotImplementedError

    def _resolve(self, manifest: DatasetManifest, key: str, default: str = "") -> Path:
        """Resolve a file path relative to the manifest root."""
        relative = manifest.files.get(key, default)
        if not relative:
            raise ValueError(f"missing file mapping for {key} in {manifest.name}")
        return Path(manifest.root_dir) / relative

    def _read_json(self, path: Path) -> Any:
        """Read a JSON file."""
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def _read_jsonl(self, path: Path) -> List[Dict[str, Any]]:
        """Read a JSONL file into a list of dictionaries."""
        rows: List[Dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if stripped:
                    rows.append(json.loads(stripped))
        return rows

    def _get_path(self, item: Dict[str, Any], field_path: str, default: Any = None) -> Any:
        """Resolve a dot-separated field path from a nested dictionary."""
        current: Any = item
        for part in field_path.split("."):
            if not isinstance(current, dict) or part not in current:
                return default
            current = current[part]
        return current

    def _as_list(self, value: Any) -> List[Any]:
        """Normalize a scalar or iterable into a list."""
        if value is None:
            return []
        if isinstance(value, list):
            return value
        return [value]


class BEIRDatasetAdapter(DatasetAdapter):
    """Load BEIR-style retrieval datasets."""

    def load(self, manifest: DatasetManifest) -> BenchmarkDataset:
        corpus_rows = self._read_jsonl(self._resolve(manifest, "corpus", default="corpus.jsonl"))
        query_rows = self._read_jsonl(self._resolve(manifest, "queries", default="queries.jsonl"))
        qrels_path = self._resolve(
            manifest,
            "qrels",
            default=f"qrels/{manifest.split}.tsv",
        )

        corpus = [
            CorpusDocument(
                doc_id=str(row["_id"]),
                title=str(row.get("title", "")),
                text=str(row.get("text", "")),
                metadata={k: v for k, v in row.items() if k not in {"_id", "title", "text"}},
            )
            for row in corpus_rows
        ]

        query_map = {str(row["_id"]): str(row.get("text", "")) for row in query_rows}
        qrels: Dict[str, List[str]] = {}
        with qrels_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped or stripped.startswith("query-id"):
                    continue
                parts = stripped.split("\t")
                if len(parts) < 3:
                    continue
                query_id = str(parts[0])
                doc_id = str(parts[1])
                score = int(parts[2])
                if score <= 0:
                    continue
                qrels.setdefault(query_id, []).append(doc_id)

        examples = [
            EvalExample(
                example_id=query_id,
                query=query_text,
                gold_node_ids=qrels.get(query_id, []),
                metadata={"dataset": manifest.name},
            )
            for query_id, query_text in query_map.items()
        ]

        return BenchmarkDataset(
            name=manifest.name,
            language=manifest.language,
            task=manifest.task,
            split=manifest.split,
            examples=examples,
            corpus=corpus,
            metadata={"adapter": manifest.adapter, "notes": manifest.notes},
        )


class MIRACLDatasetAdapter(DatasetAdapter):
    """Load MIRACL-style multilingual retrieval datasets."""

    def load(self, manifest: DatasetManifest) -> BenchmarkDataset:
        corpus_rows = self._read_jsonl(self._resolve(manifest, "corpus", default="docs.jsonl"))
        query_path = self._resolve(manifest, "queries", default="queries.tsv")
        qrels_path = self._resolve(manifest, "qrels", default="qrels.tsv")

        corpus = [
            CorpusDocument(
                doc_id=str(row.get("docid", row.get("_id", row.get("id", "")))),
                title=str(row.get("title", "")),
                text=str(row.get("text", row.get("contents", ""))),
                metadata={
                    k: v
                    for k, v in row.items()
                    if k not in {"docid", "_id", "id", "title", "text", "contents"}
                },
            )
            for row in corpus_rows
        ]

        query_map: Dict[str, str] = {}
        with query_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped:
                    continue
                parts = stripped.split("\t", maxsplit=1)
                if len(parts) != 2:
                    continue
                query_map[str(parts[0])] = str(parts[1])

        qrels: Dict[str, List[str]] = {}
        with qrels_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped:
                    continue
                parts = stripped.split("\t")
                if len(parts) < 3:
                    continue
                query_id = str(parts[0])
                if len(parts) >= 4:
                    doc_id = str(parts[2])
                    score = int(parts[3])
                else:
                    doc_id = str(parts[1])
                    score = int(parts[2])
                if score <= 0:
                    continue
                qrels.setdefault(query_id, []).append(doc_id)

        examples = [
            EvalExample(
                example_id=query_id,
                query=query_text,
                gold_node_ids=qrels.get(query_id, []),
                metadata={"dataset": manifest.name},
            )
            for query_id, query_text in query_map.items()
        ]

        return BenchmarkDataset(
            name=manifest.name,
            language=manifest.language,
            task=manifest.task,
            split=manifest.split,
            examples=examples,
            corpus=corpus,
            metadata={"adapter": manifest.adapter, "notes": manifest.notes},
        )


class JSONQADatasetAdapter(DatasetAdapter):
    """Load normalized QA datasets from JSON or JSONL files."""

    def load(self, manifest: DatasetManifest) -> BenchmarkDataset:
        dataset_path = self._resolve(manifest, "dataset", default="dataset.jsonl")
        rows = (
            self._read_jsonl(dataset_path)
            if dataset_path.suffix == ".jsonl"
            else self._read_json(dataset_path)
        )
        if isinstance(rows, dict):
            rows = rows.get(manifest.config.get("root_key", "data"), [])

        query_field = manifest.config.get("query_field", "query")
        node_field = manifest.config.get("gold_node_ids_field", "gold_node_ids")
        answer_field = manifest.config.get("answers_field", "gold_answer_contains")
        id_field = manifest.config.get("id_field", "id")

        examples: List[EvalExample] = []
        for index, row in enumerate(rows):
            example_id = str(self._get_path(row, id_field, index))
            query = str(self._get_path(row, query_field, ""))
            gold_node_ids = [
                str(value) for value in self._as_list(self._get_path(row, node_field, []))
            ]
            gold_answers = [
                str(value) for value in self._as_list(self._get_path(row, answer_field, []))
            ]
            metadata = dict(row)
            examples.append(
                EvalExample(
                    example_id=example_id,
                    query=query,
                    gold_node_ids=gold_node_ids,
                    gold_answer_contains=gold_answers,
                    metadata=metadata,
                )
            )

        corpus: List[CorpusDocument] = []
        corpus_file = manifest.files.get("corpus")
        if corpus_file:
            for row in self._read_jsonl(Path(manifest.root_dir) / corpus_file):
                corpus.append(
                    CorpusDocument(
                        doc_id=str(row.get("doc_id", row.get("id", row.get("_id", "")))),
                        title=str(row.get("title", "")),
                        text=str(row.get("text", row.get("content", ""))),
                        metadata={
                            k: v
                            for k, v in row.items()
                            if k not in {"doc_id", "id", "_id", "title", "text", "content"}
                        },
                    )
                )

        return BenchmarkDataset(
            name=manifest.name,
            language=manifest.language,
            task=manifest.task,
            split=manifest.split,
            examples=examples,
            corpus=corpus,
            metadata={"adapter": manifest.adapter, "notes": manifest.notes},
        )


class LongBenchDatasetAdapter(DatasetAdapter):
    """Load answer-quality subsets exported from LongBench."""

    def load(self, manifest: DatasetManifest) -> BenchmarkDataset:
        dataset_path = self._resolve(manifest, "dataset", default="test.jsonl")
        rows = self._read_jsonl(dataset_path)
        query_field = manifest.config.get("query_field", "input")
        answer_field = manifest.config.get("answers_field", "answers")
        context_field = manifest.config.get("context_field", "context")

        examples: List[EvalExample] = []
        corpus: List[CorpusDocument] = []
        for index, row in enumerate(rows):
            example_id = str(row.get("_id", index))
            query = str(row.get(query_field, ""))
            answers = [str(answer) for answer in self._as_list(row.get(answer_field, []))]
            context = str(row.get(context_field, ""))

            examples.append(
                EvalExample(
                    example_id=example_id,
                    query=query,
                    gold_answer_contains=answers,
                    metadata=dict(row),
                )
            )
            if context:
                corpus.append(
                    CorpusDocument(
                        doc_id=f"{example_id}-context",
                        title=f"{manifest.name}:{example_id}",
                        text=context,
                        metadata={"example_id": example_id},
                    )
                )

        return BenchmarkDataset(
            name=manifest.name,
            language=manifest.language,
            task=manifest.task,
            split=manifest.split,
            examples=examples,
            corpus=corpus,
            metadata={"adapter": manifest.adapter, "notes": manifest.notes},
        )


ADAPTER_REGISTRY = {
    "beir": BEIRDatasetAdapter(),
    "jsonqa": JSONQADatasetAdapter(),
    "longbench": LongBenchDatasetAdapter(),
    "miracl": MIRACLDatasetAdapter(),
}
