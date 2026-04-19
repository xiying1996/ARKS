#!/usr/bin/env python3
"""Download and normalize the built-in public baseline datasets."""

from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import subprocess
import tarfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterable, Iterator

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")
os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "30")

from huggingface_hub import hf_hub_download


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DOWNLOAD_DIR = ROOT / ".downloads"
HF_DIR = ROOT / ".hf_probe" / "downloads"


DATASET_ORDER = [
    "beir_scifact_en",
    "beir_hotpotqa_en",
    "miracl_zh",
    "dureader_retrieval_zh",
    "qasper_en",
    "longbench_multifieldqa_zh",
]

BEIR_SOURCES = {
    "beir_scifact_en": {
        "hf_repo": "BeIR/scifact",
        "hf_qrels_repo": "BeIR/scifact-qrels",
        "fallback_url": "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scifact.zip",
    },
    "beir_hotpotqa_en": {
        "hf_repo": "BeIR/hotpotqa",
        "hf_qrels_repo": "BeIR/hotpotqa-qrels",
        "fallback_url": "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/hotpotqa.zip",
    },
}


def run_command(args: list[str]) -> None:
    subprocess.run(args, check=True)


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def should_skip(root: Path, required_files: Iterable[str], force: bool) -> bool:
    if force:
        return False
    return all((root / relative).exists() for relative in required_files)


def download_url(url: str, destination: Path) -> Path:
    ensure_dir(destination.parent)
    partial = destination.with_suffix(destination.suffix + ".part")
    if destination.exists():
        return destination

    run_command(
        [
            "curl",
            "-L",
            "--fail",
            "--retry",
            "5",
            "--retry-delay",
            "2",
            "-C",
            "-",
            "-o",
            str(partial),
            url,
        ]
    )
    partial.replace(destination)
    return destination


def hf_download(repo_id: str, filename: str, local_dir: Path) -> Path:
    ensure_dir(local_dir)
    attempts = 3
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            path = hf_hub_download(
                repo_id=repo_id,
                repo_type="dataset",
                filename=filename,
                local_dir=str(local_dir),
            )
            return Path(path)
        except Exception as error:
            last_error = error
            if attempt >= attempts:
                break
            print(
                f"[retry] hf_download repo={repo_id} file={filename} "
                f"attempt={attempt}/{attempts} error={error!r}"
            )
            time.sleep(3)
    assert last_error is not None
    raise last_error


def write_json(path: Path, payload: dict) -> None:
    ensure_dir(path.parent)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def write_manifest(root: Path, *, name: str, split: str, files: list[str], source: dict) -> None:
    write_json(
        root / "_source.json",
        {
            "dataset": name,
            "split": split,
            "downloaded_at": datetime.now(timezone.utc).isoformat(),
            "files": files,
            "source": source,
        },
    )


def dedupe(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in values:
        value = raw.strip()
        if not value or value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def as_list(value: object) -> list[object]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def iter_gzip_lines(path: Path) -> Iterator[str]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if stripped:
                yield stripped


def convert_beir_dataset(name: str, *, force: bool) -> None:
    destination = DATA_DIR / "beir" / ("scifact" if "scifact" in name else "hotpotqa")
    required = ["corpus.jsonl", "queries.jsonl", "qrels/test.tsv"]
    if should_skip(destination, required, force):
        print(f"[skip] {name} already prepared at {destination}")
        return

    if destination.exists() and force:
        shutil.rmtree(destination)
    ensure_dir(destination)

    source = BEIR_SOURCES[name]
    repo_dir = HF_DIR / destination.name
    try:
        corpus_gz = hf_download(source["hf_repo"], "corpus.jsonl.gz", repo_dir)
        queries_gz = hf_download(source["hf_repo"], "queries.jsonl.gz", repo_dir)
        qrels_tsv = hf_download(source["hf_qrels_repo"], "test.tsv", repo_dir / "qrels")

        with gzip.open(corpus_gz, "rt", encoding="utf-8") as source_handle, (
            destination / "corpus.jsonl"
        ).open("w", encoding="utf-8") as sink:
            shutil.copyfileobj(source_handle, sink)

        with gzip.open(queries_gz, "rt", encoding="utf-8") as source_handle, (
            destination / "queries.jsonl"
        ).open("w", encoding="utf-8") as sink:
            shutil.copyfileobj(source_handle, sink)

        ensure_dir((destination / "qrels").parent)
        ensure_dir(destination / "qrels")
        shutil.copy2(qrels_tsv, destination / "qrels" / "test.tsv")
        source_info = {
            "type": "huggingface",
            "repo_id": source["hf_repo"],
            "qrels_repo_id": source["hf_qrels_repo"],
        }
    except Exception as error:
        print(f"[warn] failed to download {name} from HF mirror: {error!r}")
        archive = download_url(
            source["fallback_url"], DOWNLOAD_DIR / "beir" / f"{destination.name}.zip"
        )
        with TemporaryDirectory(prefix=f"{destination.name}-", dir=str(DOWNLOAD_DIR / "tmp")) as temp_dir:
            temp_root = Path(temp_dir)
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(temp_root)

            extracted_root = temp_root / destination.name
            if not extracted_root.exists():
                candidates = [path for path in temp_root.iterdir() if path.is_dir()]
                if len(candidates) != 1:
                    raise RuntimeError(f"could not locate extracted BEIR root for {name}")
                extracted_root = candidates[0]

            for relative in required:
                source_path = extracted_root / relative
                target_path = destination / relative
                ensure_dir(target_path.parent)
                shutil.copy2(source_path, target_path)
        source_info = {"type": "url", "url": source["fallback_url"]}

    write_manifest(
        destination,
        name=name,
        split="test",
        files=required,
        source=source_info,
    )
    print(f"[done] {name} -> {destination}")


def convert_miracl_zh(*, force: bool) -> None:
    destination = DATA_DIR / "miracl" / "zh"
    required = ["docs.jsonl", "queries.tsv", "qrels.tsv"]
    if should_skip(destination, required, force):
        print(f"[skip] miracl_zh already prepared at {destination}")
        return

    if destination.exists() and force:
        shutil.rmtree(destination)
    ensure_dir(destination)

    repo_topics = HF_DIR / "miracl-topics"
    repo_corpus = HF_DIR / "miracl-corpus"
    topics_path = hf_download(
        "miracl/miracl",
        "miracl-v1.0-zh/topics/topics.miracl-v1.0-zh-dev.tsv",
        repo_topics,
    )
    qrels_path = hf_download(
        "miracl/miracl",
        "miracl-v1.0-zh/qrels/qrels.miracl-v1.0-zh-dev.tsv",
        repo_topics,
    )

    shard_paths = [
        hf_download(
            "miracl/miracl-corpus",
            f"miracl-corpus-v1.0-zh/docs-{index}.jsonl.gz",
            repo_corpus,
        )
        for index in range(10)
    ]

    shutil.copy2(topics_path, destination / "queries.tsv")
    shutil.copy2(qrels_path, destination / "qrels.tsv")

    docs_path = destination / "docs.jsonl"
    with docs_path.open("w", encoding="utf-8") as sink:
        for shard_path in shard_paths:
            print(f"[merge] miracl_zh {shard_path.name}")
            for line in iter_gzip_lines(shard_path):
                sink.write(line)
                sink.write("\n")

    write_manifest(
        destination,
        name="miracl_zh",
        split="dev",
        files=required,
        source={
            "type": "huggingface",
            "repo_ids": ["miracl/miracl", "miracl/miracl-corpus"],
            "language": "zh",
        },
    )
    print(f"[done] miracl_zh -> {destination}")


def convert_dureader_retrieval(*, force: bool) -> None:
    destination = DATA_DIR / "dureader" / "retrieval"
    required = ["dataset.jsonl", "corpus.jsonl"]
    if should_skip(destination, required, force):
        print(f"[skip] dureader_retrieval_zh already prepared at {destination}")
        return

    if destination.exists() and force:
        shutil.rmtree(destination)
    ensure_dir(destination)

    ranking_dir = HF_DIR / "dureader-ranking"
    corpus_dir = HF_DIR / "dureader-corpus"
    ranking_path = hf_download(
        "zyznull/dureader-retrieval-ranking",
        "dev.jsonl.gz",
        ranking_dir,
    )
    corpus_path = hf_download(
        "zyznull/dureader-retrieval-corpus",
        "passage_collection.tsv.gz",
        corpus_dir,
    )

    dataset_path = destination / "dataset.jsonl"
    with dataset_path.open("w", encoding="utf-8") as sink:
        for raw_line in iter_gzip_lines(ranking_path):
            item = json.loads(raw_line)
            positive_passages = item.get("positive_passages", [])
            row = {
                "question_id": str(item.get("query_id", item.get("id", ""))),
                "question": str(item.get("query", item.get("question", ""))),
                "gold_node_ids": dedupe(
                    str(passage.get("docid", ""))
                    for passage in positive_passages
                    if isinstance(passage, dict)
                ),
                "answers": dedupe(str(answer) for answer in as_list(item.get("answers"))),
                "positive_passages": positive_passages,
            }
            sink.write(json.dumps(row, ensure_ascii=False))
            sink.write("\n")

    corpus_jsonl = destination / "corpus.jsonl"
    with corpus_jsonl.open("w", encoding="utf-8") as sink:
        with gzip.open(corpus_path, "rt", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.rstrip("\n")
                if not stripped:
                    continue
                doc_id, text = stripped.split("\t", maxsplit=1)
                sink.write(
                    json.dumps({"doc_id": doc_id, "text": text}, ensure_ascii=False)
                )
                sink.write("\n")

    write_manifest(
        destination,
        name="dureader_retrieval_zh",
        split="dev",
        files=required,
        source={
            "type": "huggingface",
            "repo_ids": [
                "zyznull/dureader-retrieval-corpus",
                "zyznull/dureader-retrieval-ranking",
            ],
        },
    )
    print(f"[done] dureader_retrieval_zh -> {destination}")


def normalize_qasper_answer(answer: dict) -> list[str]:
    if answer.get("unanswerable"):
        return []

    spans = [str(span) for span in answer.get("extractive_spans", []) if str(span).strip()]
    free_form = str(answer.get("free_form_answer", "")).strip()
    values = list(spans)
    if free_form:
        values.append(free_form)
    if not values and "yes_no" in answer:
        yes_no = answer.get("yes_no")
        if isinstance(yes_no, bool):
            values.append("yes" if yes_no else "no")
    return dedupe(values)


def convert_qasper(*, force: bool) -> None:
    destination = DATA_DIR / "qasper"
    required = ["dataset.jsonl"]
    if should_skip(destination, required, force):
        print(f"[skip] qasper_en already prepared at {destination}")
        return

    if destination.exists() and force:
        shutil.rmtree(destination)
    ensure_dir(destination)

    archive = download_url(
        "https://qasper-dataset.s3.us-west-2.amazonaws.com/qasper-train-dev-v0.3.tgz",
        DOWNLOAD_DIR / "qasper" / "qasper-train-dev-v0.3.tgz",
    )

    raw_payload: dict | None = None
    with tarfile.open(archive, "r:gz") as bundle:
        for member in bundle.getmembers():
            if member.name.endswith("qasper-dev-v0.3.json"):
                handle = bundle.extractfile(member)
                if handle is None:
                    raise RuntimeError("failed to extract qasper dev split")
                raw_payload = json.loads(handle.read().decode("utf-8"))
                break
    if raw_payload is None:
        raise RuntimeError("qasper dev split not found in archive")

    dataset_path = destination / "dataset.jsonl"
    kept = 0
    with dataset_path.open("w", encoding="utf-8") as sink:
        for paper_id, paper in raw_payload.items():
            for qa in paper.get("qas", []):
                answers: list[str] = []
                evidence: list[str] = []
                for annotated in qa.get("answers", []):
                    answer = annotated.get("answer", {})
                    answers.extend(normalize_qasper_answer(answer))
                    evidence.extend(str(text) for text in answer.get("evidence", []))
                    evidence.extend(
                        str(text) for text in answer.get("highlighted_evidence", [])
                    )
                answers = dedupe(answers)
                if not answers:
                    continue
                row = {
                    "question_id": str(qa.get("question_id", "")),
                    "question": str(qa.get("question", "")),
                    "answers": answers,
                    "paper_id": str(paper_id),
                    "title": str(paper.get("title", "")),
                    "abstract": str(paper.get("abstract", "")),
                    "search_query": str(qa.get("search_query", "")),
                    "evidence": dedupe(evidence),
                }
                sink.write(json.dumps(row, ensure_ascii=False))
                sink.write("\n")
                kept += 1

    write_manifest(
        destination,
        name="qasper_en",
        split="dev",
        files=required,
        source={
            "type": "url",
            "url": "https://qasper-dataset.s3.us-west-2.amazonaws.com/qasper-train-dev-v0.3.tgz",
            "kept_examples": kept,
        },
    )
    print(f"[done] qasper_en -> {destination}")


def convert_longbench_multifieldqa_zh(*, force: bool) -> None:
    destination = DATA_DIR / "longbench" / "multifieldqa_zh"
    required = ["test.jsonl"]
    if should_skip(destination, required, force):
        print(f"[skip] longbench_multifieldqa_zh already prepared at {destination}")
        return

    if destination.exists() and force:
        shutil.rmtree(destination)
    ensure_dir(destination)

    archive = hf_download("zai-org/LongBench", "data.zip", HF_DIR / "longbench")

    target_member: str | None = None
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.namelist():
            if member.endswith("multifieldqa_zh.jsonl"):
                target_member = member
                break
        if target_member is None:
            raise RuntimeError("multifieldqa_zh.jsonl not found in LongBench archive")
        with bundle.open(target_member) as source, (destination / "test.jsonl").open(
            "wb"
        ) as sink:
            shutil.copyfileobj(source, sink)

    write_manifest(
        destination,
        name="longbench_multifieldqa_zh",
        split="test",
        files=required,
        source={"type": "huggingface", "repo_id": "zai-org/LongBench"},
    )
    print(f"[done] longbench_multifieldqa_zh -> {destination}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--datasets",
        nargs="+",
        default=DATASET_ORDER,
        choices=DATASET_ORDER + ["all"],
        help="Dataset names to download. Default: all built-in public baselines.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Rebuild the normalized export even if target files already exist.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    selected = DATASET_ORDER if "all" in args.datasets else args.datasets
    ensure_dir(DATA_DIR)
    ensure_dir(DOWNLOAD_DIR)
    ensure_dir(HF_DIR)
    ensure_dir(DOWNLOAD_DIR / "tmp")

    for name in selected:
        if name in BEIR_SOURCES:
            convert_beir_dataset(name, force=args.force)
        elif name == "miracl_zh":
            convert_miracl_zh(force=args.force)
        elif name == "dureader_retrieval_zh":
            convert_dureader_retrieval(force=args.force)
        elif name == "qasper_en":
            convert_qasper(force=args.force)
        elif name == "longbench_multifieldqa_zh":
            convert_longbench_multifieldqa_zh(force=args.force)
        else:
            raise ValueError(f"unknown dataset: {name}")


if __name__ == "__main__":
    main()
