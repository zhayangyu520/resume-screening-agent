"""评测 runner 测试：空数据、成功、失败和模型不可用。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evaluation.runner import (
    EvaluationDataError,
    _git_commit,
    load_labels,
    run_evaluation,
)

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"


def _write_labels(path: Path, items: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items),
        encoding="utf-8",
    )


def _label(expected_degree: str, case_id: str = "TEST-001") -> dict:
    return {
        "case_id": case_id,
        "type": "field_extraction",
        "input": {"resume_id": "R-001"},
        "expected": {"education.degree": expected_degree},
    }


def test_load_labels_empty_file(tmp_path) -> None:
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    assert load_labels(empty) == []


def test_load_labels_rejects_bad_format(tmp_path) -> None:
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"case_id": "X"}\n', encoding="utf-8")
    with pytest.raises(EvaluationDataError):
        load_labels(bad)
    invalid_doc = tmp_path / "invalid.jsonl"
    invalid_doc.write_text("not json\n", encoding="utf-8")
    with pytest.raises(EvaluationDataError):
        load_labels(invalid_doc)


def test_run_evaluation_empty_dataset(tmp_path) -> None:
    labels = tmp_path / "empty.jsonl"
    labels.write_text("", encoding="utf-8")
    report = run_evaluation(DATA_DIR, labels, {})
    assert report["metrics"]["total_cases"] == 0
    assert report["metrics"]["overall_accuracy"] == 0.0
    assert report["failures"] == []


def test_run_evaluation_single_success(tmp_path) -> None:
    labels = tmp_path / "single.jsonl"
    _write_labels(labels, [_label("本科")])
    report = run_evaluation(DATA_DIR, labels, {})
    assert report["metrics"]["total_cases"] == 1
    assert report["metrics"]["passed_cases"] == 1
    assert report["cases"][0]["actual"]["education.degree"] == "本科"


def test_run_evaluation_partial_failure_keeps_case(tmp_path) -> None:
    labels = tmp_path / "fail.jsonl"
    _write_labels(labels, [_label("博士")])
    report = run_evaluation(DATA_DIR, labels, {})
    assert report["metrics"]["failed_cases"] == 1
    assert report["failures"][0]["case_id"] == "TEST-001"
    assert "education.degree" in report["failures"][0]["reason"]


def test_run_evaluation_records_model_unavailable(tmp_path, monkeypatch) -> None:
    labels = tmp_path / "model.jsonl"
    _write_labels(labels, [_label("本科")])

    def unavailable(*args, **kwargs):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr("evaluation.runner.extract_resume", unavailable)
    report = run_evaluation(DATA_DIR, labels, {})
    assert report["metrics"]["failed_cases"] == 1
    assert "model unavailable" in report["failures"][0]["reason"]


def test_git_commit_falls_back_to_git_metadata(tmp_path) -> None:
    """容器内没有 git 命令时，报告仍能从 .git/HEAD 读取短提交号。"""
    git_dir = tmp_path / ".git"
    ref_dir = git_dir / "refs" / "heads"
    ref_dir.mkdir(parents=True)
    commit = "1234567890abcdef1234567890abcdef12345678"
    (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (ref_dir / "main").write_text(commit + "\n", encoding="utf-8")

    assert _git_commit(tmp_path) == commit[:7]
