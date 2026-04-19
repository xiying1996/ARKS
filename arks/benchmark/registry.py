"""Built-in bilingual public baseline dataset registry."""

from arks.benchmark.types import DatasetManifest, SuiteManifest


PUBLIC_BASELINE_DATASETS = {
    "beir_scifact_en": DatasetManifest(
        name="beir_scifact_en",
        adapter="beir",
        language="en",
        task="retrieval",
        root_dir="benchmarks/data/beir/scifact",
        split="test",
        files={
            "corpus": "corpus.jsonl",
            "queries": "queries.jsonl",
            "qrels": "qrels/test.tsv",
        },
        notes="English retrieval baseline for evidence-heavy scientific claims.",
    ),
    "beir_hotpotqa_en": DatasetManifest(
        name="beir_hotpotqa_en",
        adapter="beir",
        language="en",
        task="retrieval",
        root_dir="benchmarks/data/beir/hotpotqa",
        split="test",
        files={
            "corpus": "corpus.jsonl",
            "queries": "queries.jsonl",
            "qrels": "qrels/test.tsv",
        },
        notes="English multi-hop retrieval baseline using the BEIR export of HotpotQA.",
    ),
    "miracl_zh": DatasetManifest(
        name="miracl_zh",
        adapter="miracl",
        language="zh",
        task="retrieval",
        root_dir="benchmarks/data/miracl/zh",
        split="dev",
        files={
            "corpus": "docs.jsonl",
            "queries": "queries.tsv",
            "qrels": "qrels.tsv",
        },
        notes="Chinese retrieval baseline for multilingual open retrieval.",
    ),
    "dureader_retrieval_zh": DatasetManifest(
        name="dureader_retrieval_zh",
        adapter="jsonqa",
        language="zh",
        task="hybrid",
        root_dir="benchmarks/data/dureader/retrieval",
        split="dev",
        files={
            "dataset": "dataset.jsonl",
            "corpus": "corpus.jsonl",
        },
        config={
            "id_field": "question_id",
            "query_field": "question",
            "gold_node_ids_field": "gold_node_ids",
            "answers_field": "answers",
        },
        notes="Chinese retrieval QA baseline. Use a normalized export with explicit gold_node_ids.",
    ),
    "qasper_en": DatasetManifest(
        name="qasper_en",
        adapter="jsonqa",
        language="en",
        task="answer",
        root_dir="benchmarks/data/qasper",
        split="dev",
        files={"dataset": "dataset.jsonl"},
        config={
            "id_field": "question_id",
            "query_field": "question",
            "answers_field": "answers",
        },
        notes=(
            "English long-document answer-quality baseline. "
            "Smoke-test baseline uses title plus abstract context only and excludes evidence labels."
        ),
    ),
    "longbench_multifieldqa_zh": DatasetManifest(
        name="longbench_multifieldqa_zh",
        adapter="longbench",
        language="zh",
        task="answer",
        root_dir="benchmarks/data/longbench/multifieldqa_zh",
        split="test",
        files={"dataset": "test.jsonl"},
        notes="Chinese long-context answer-quality baseline from LongBench.",
    ),
}


BILINGUAL_PUBLIC_BASELINE_SUITE = SuiteManifest(
    name="bilingual_public_baseline",
    description="Public bilingual baseline spanning English and Chinese retrieval plus answer-quality tasks.",
    datasets=[
        PUBLIC_BASELINE_DATASETS["beir_scifact_en"],
        PUBLIC_BASELINE_DATASETS["beir_hotpotqa_en"],
        PUBLIC_BASELINE_DATASETS["miracl_zh"],
        PUBLIC_BASELINE_DATASETS["dureader_retrieval_zh"],
        PUBLIC_BASELINE_DATASETS["qasper_en"],
        PUBLIC_BASELINE_DATASETS["longbench_multifieldqa_zh"],
    ],
)
