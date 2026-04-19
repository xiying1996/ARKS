"""Core types for the standalone benchmark framework."""

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List

from arks.eval import EvalExample


@dataclass
class CorpusDocument:
    """A normalized document entry in a benchmark corpus."""

    doc_id: str
    title: str
    text: str
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BenchmarkDataset:
    """A normalized benchmark dataset ready for evaluation."""

    name: str
    language: str
    task: str
    split: str
    examples: List[EvalExample]
    corpus: List[CorpusDocument] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the dataset metadata without dumping full corpus text."""
        return {
            "name": self.name,
            "language": self.language,
            "task": self.task,
            "split": self.split,
            "num_examples": len(self.examples),
            "num_documents": len(self.corpus),
            "metadata": dict(self.metadata),
        }


@dataclass
class DatasetManifest:
    """Configuration for loading one benchmark dataset."""

    name: str
    adapter: str
    language: str
    task: str
    root_dir: str
    split: str = "test"
    files: Dict[str, str] = field(default_factory=dict)
    config: Dict[str, Any] = field(default_factory=dict)
    notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Serialize manifest configuration."""
        return asdict(self)


@dataclass
class SuiteManifest:
    """A suite of datasets forming one benchmark baseline."""

    name: str
    datasets: List[DatasetManifest]
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Serialize suite configuration."""
        return {
            "name": self.name,
            "description": self.description,
            "datasets": [dataset.to_dict() for dataset in self.datasets],
        }
