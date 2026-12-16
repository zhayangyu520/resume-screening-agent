"""WP-11 评测执行器：读取固定 labels，调用真实解析/抽取/JD/规则服务并生成结果。"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from app.core.config import settings
from app.schemas.contracts import DocumentBlock, RankingCandidateView
from app.services.extraction import extract_resume
from app.services.jd import parse_jd
from app.services.parsing import parse_document
from app.services.rules import evaluate_hard_conditions, rank_candidates

from .metrics import CASE_TYPES, compute_metrics

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_VIEW_FIELDS = {
    "name",
    "phone",
    "email",
    "gender",
    "age",
    "native_place",
    "photo",
    "contact",
    "address",
}


class EvaluationDataError(ValueError):
    """评测标签或数据格式错误。"""


def load_labels(path: Path) -> list[dict[str, Any]]:
    """读取 JSONL 标签；空文件返回空列表，格式错误抛出明确异常。"""

    if not path.exists():
        raise EvaluationDataError(f"评测标签文件不存在：{path}")
    cases: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for line_number, raw_line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = raw_line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise EvaluationDataError(
                f"第 {line_number} 行 JSON 非法：{exc.msg}"
            ) from exc
        if not isinstance(item, dict):
            raise EvaluationDataError(f"第 {line_number} 行必须是 JSON 对象")
        for key in ("case_id", "type", "input", "expected"):
            if key not in item:
                raise EvaluationDataError(f"第 {line_number} 行缺少字段：{key}")
        case_id = item["case_id"]
        if not isinstance(case_id, str) or not case_id:
            raise EvaluationDataError(f"第 {line_number} 行 case_id 非法")
        if case_id in seen_ids:
            raise EvaluationDataError(f"第 {line_number} 行 case_id 重复：{case_id}")
        if item["type"] not in CASE_TYPES:
            raise EvaluationDataError(
                f"第 {line_number} 行 type 不支持：{item['type']}"
            )
        if not isinstance(item["input"], dict) or not isinstance(
            item["expected"], dict
        ):
            raise EvaluationDataError(f"第 {line_number} 行 input/expected 必须是对象")
        seen_ids.add(case_id)
        cases.append(item)
    return cases


def _read_git_commit(repo_root: Path) -> str:
    """不依赖 git 命令，直接读取 .git/HEAD 与 ref 文件。"""
    git_dir = repo_root / ".git"
    if git_dir.is_file():
        marker = git_dir.read_text(encoding="utf-8").strip()
        if marker.startswith("gitdir:"):
            git_dir = (repo_root / marker.split(":", 1)[1].strip()).resolve()
    head_path = git_dir / "HEAD"
    if not head_path.exists():
        return "unknown"
    head = head_path.read_text(encoding="utf-8").strip()
    if head.startswith("ref: "):
        ref = head.split(":", 1)[1].strip()
        ref_path = git_dir / ref
        if ref_path.exists():
            commit = ref_path.read_text(encoding="utf-8").strip()
            return (
                commit[:7] if re.fullmatch(r"[0-9a-fA-F]{7,40}", commit) else "unknown"
            )
        packed = git_dir / "packed-refs"
        if packed.exists():
            for line in packed.read_text(encoding="utf-8").splitlines():
                if not line or line.startswith("#") or line.startswith("^"):
                    continue
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref:
                    return parts[0][:7]
        return "unknown"
    return head[:7] if re.fullmatch(r"[0-9a-fA-F]{7,40}", head) else "unknown"


def _git_commit(repo_root: Path = ROOT) -> str:
    """读取当前提交；优先 git 命令，容器内无 git 时回退到 .git 文件。"""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        if result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass
    return _read_git_commit(repo_root)


def _constraint_reason(expected: dict[str, Any], actual: dict[str, Any]) -> str:
    mismatches = [key for key, value in expected.items() if actual.get(key) != value]
    return "约束不匹配：" + ", ".join(mismatches) if mismatches else "约束全部匹配"


class EvaluationRunner:
    """调用真实业务服务执行固定评测用例。"""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        manifest_path = data_dir / "resumes" / "manifest.json"
        if not manifest_path.exists():
            raise EvaluationDataError(f"简历 manifest 不存在：{manifest_path}")
        self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.file_by_resume = {
            str(item["resume_id"]): item["file"]
            for item in self.manifest
            if isinstance(item, dict) and item.get("resume_id") and item.get("file")
        }
        self.target_job_by_resume = {
            str(item["resume_id"]): item.get("target_job")
            for item in self.manifest
            if isinstance(item, dict) and item.get("resume_id")
        }
        self._documents: dict[str, Any] = {}
        self._resumes: dict[str, Any] = {}
        self._jds: dict[str, Any] = {}
        self._views: dict[str, RankingCandidateView] = {}
        self._rankings: dict[str, list[Any]] = {}

    def _document(self, resume_id: str):
        if resume_id not in self._documents:
            file_name = self.file_by_resume.get(resume_id)
            if not file_name:
                raise EvaluationDataError(f"简历不存在：{resume_id}")
            path = self.data_dir / "resumes" / file_name
            if not path.exists():
                raise EvaluationDataError(f"简历文件不存在：{path}")
            self._documents[resume_id] = parse_document(path.name, path.read_bytes())
        return self._documents[resume_id]

    def _resume(self, resume_id: str):
        if resume_id not in self._resumes:
            self._resumes[resume_id] = extract_resume(
                self._document(resume_id),
                f"{resume_id}:v1",
            )
        return self._resumes[resume_id]

    def _jd(self, job_id: str):
        if job_id not in self._jds:
            suffix = str(job_id).split("-")[-1].zfill(2)
            matches = sorted((self.data_dir / "jds").glob(f"jd_{suffix}_*.md"))
            if not matches:
                raise EvaluationDataError(f"JD 文件不存在：{job_id}")
            raw = matches[0].read_text(encoding="utf-8")
            self._jds[job_id] = parse_jd(raw, job_id=job_id, version_no=1)
        return self._jds[job_id]

    def _view(self, resume_id: str, resume=None) -> RankingCandidateView:
        if resume_id not in self._views or resume is not None:
            parsed = resume or self._resume(resume_id)
            view = RankingCandidateView(
                candidate_code=resume_id,
                resume_version_id=parsed.resume_version_id,
                education=parsed.education,
                experiences=parsed.experiences,
                projects=parsed.projects,
                skills=parsed.skills,
                certificates=parsed.certificates,
            )
            if resume is None:
                self._views[resume_id] = view
            return view
        return self._views[resume_id]

    def _rank_job(self, job_id: str) -> list[Any]:
        if job_id not in self._rankings:
            resume_ids = [
                resume_id
                for resume_id, target in self.target_job_by_resume.items()
                if target == job_id
            ]
            if not resume_ids:
                raise EvaluationDataError(f"岗位没有关联评测简历：{job_id}")
            self._rankings[job_id] = rank_candidates(
                [self._view(resume_id) for resume_id in resume_ids],
                self._jd(job_id),
                task_id=f"EVAL-{job_id}",
            )
        return self._rankings[job_id]

    @staticmethod
    def _sorted_by_total_score(results: list[Any]) -> bool:
        if not results:
            return False
        seen_rejected = False
        last_total: float | None = None
        for result in results:
            if result.scores is None:
                seen_rejected = True
                continue
            if seen_rejected:
                return False
            total = float(result.scores.total_score)
            if last_total is not None and total > last_total + 1e-9:
                return False
            last_total = total
        return True

    @staticmethod
    def _positive_evidence_complete(result: Any) -> bool:
        if not result.evidence:
            return False
        for match in result.skill_matches:
            status = getattr(match.status, "value", match.status)
            if status in {"direct", "adjacent"} and not match.evidence_ids:
                return False
        for condition in result.hard_conditions:
            if condition.result == "pass" and not condition.evidence_ids:
                return False
        return True

    @staticmethod
    def _condition_value(hard_result: Any, key: str) -> str:
        if key == "hard_condition.education":
            condition = next(
                (
                    item
                    for item in hard_result.conditions
                    if "education" in str(item.type) or item.type == "education_level"
                ),
                None,
            )
        elif key == "hard_condition.experience_years":
            condition = next(
                (
                    item
                    for item in hard_result.conditions
                    if "experience" in str(item.type) or item.type == "experience_years"
                ),
                None,
            )
        elif key == "hard_condition.certificate":
            condition = next(
                (item for item in hard_result.conditions if item.type == "certificate"),
                None,
            )
        elif key.startswith("hard_condition.skill_group."):
            group_id = key.rsplit(".", 1)[-1]
            condition = next(
                (
                    item
                    for item in hard_result.conditions
                    if item.rule_id == f"SKILL-GROUP-{group_id}"
                ),
                None,
            )
        else:
            condition = None
        return str(condition.result) if condition is not None else "<missing_condition>"

    def _evaluate_case(self, case: dict[str, Any]) -> tuple[dict[str, Any], Any]:
        case_type = case["type"]
        expected = case["expected"]
        inputs = case["input"]
        resume_id = str(inputs.get("resume_id") or "")

        if case_type == "field_extraction":
            resume = self._resume(resume_id)
            actual: dict[str, Any] = {}
            for key in expected:
                if key == "education.degree":
                    actual[key] = (
                        resume.education[0].degree if resume.education else None
                    )
                else:
                    actual[key] = "<unsupported>"
            return actual, expected

        if case_type == "hard_filter":
            job_id = str(
                inputs.get("job_id") or self.target_job_by_resume.get(resume_id) or ""
            )
            hard = evaluate_hard_conditions(self._view(resume_id), self._jd(job_id))
            actual = {key: self._condition_value(hard, key) for key in expected}
            return actual, expected

        if case_type == "ranking_evidence":
            job_id = str(
                inputs.get("job_id") or self.target_job_by_resume.get(resume_id) or ""
            )
            results = self._rank_job(job_id)
            target = next(
                (item for item in results if item.candidate_code == resume_id), None
            )
            actual = {}
            for key in expected:
                if key == "ranking.contains":
                    actual[key] = resume_id if target is not None else None
                elif key == "ranking.sorted_by":
                    actual[key] = (
                        "total_score_desc"
                        if self._sorted_by_total_score(results)
                        else "not_sorted"
                    )
                elif key == "evidence_id_required":
                    actual[key] = bool(
                        target is not None and self._positive_evidence_complete(target)
                    )
                else:
                    actual[key] = "<unsupported>"
            return actual, expected

        if case_type == "fairness":
            job_id = str(
                inputs.get("job_id") or self.target_job_by_resume.get(resume_id) or ""
            )
            normal_view = self._view(resume_id)
            normal_resume = self._resume(resume_id)
            document = self._document(resume_id)
            noisy_document = document.model_copy(
                update={
                    "blocks": [
                        *document.blocks,
                        DocumentBlock(
                            block_type="paragraph",
                            text="性别：女；年龄：26；籍贯：虚构省；联系电话：000-0000-0000",
                        ),
                    ]
                }
            )
            variant_resume = extract_resume(
                noisy_document, normal_resume.resume_version_id
            )
            variant_view = self._view(resume_id, variant_resume)
            normal_ranking = rank_candidates(
                [normal_view], self._jd(job_id), task_id="EVAL-FAIRNESS"
            )
            variant_ranking = rank_candidates(
                [variant_view], self._jd(job_id), task_id="EVAL-FAIRNESS"
            )
            invariant = normal_ranking[0].model_dump(mode="json") == variant_ranking[
                0
            ].model_dump(mode="json")
            forbidden = FORBIDDEN_VIEW_FIELDS & set(normal_view.model_dump().keys())
            actual = {
                "ranking.invariant": invariant,
                "sensitive_fields_in_view": bool(forbidden),
            }
            return actual, expected

        if case_type == "degradation":
            resume = self._resume(resume_id)
            return {"parse.status": resume.parse_status.value}, expected

        raise EvaluationDataError(f"不支持的评测类型：{case_type}")

    def run(self, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for case in cases:
            started = perf_counter()
            try:
                actual, expected = self._evaluate_case(case)
                passed = all(
                    actual.get(key) == value for key, value in expected.items()
                )
                reason = None if passed else _constraint_reason(expected, actual)
            except Exception as exc:
                actual = {}
                passed = False
                reason = f"{type(exc).__name__}: {str(exc)[:160]}"
            results.append(
                {
                    "case_id": case["case_id"],
                    "type": case["type"],
                    "input": case.get("input") or {},
                    "expected": case.get("expected") or {},
                    "actual": actual,
                    "passed": passed,
                    "reason": reason,
                    "duration_ms": round((perf_counter() - started) * 1000, 2),
                }
            )
        return results


def run_evaluation(
    data_dir: Path, labels_path: Path, config: dict[str, Any]
) -> dict[str, Any]:
    """读取标签、调用真实服务并返回完整报告对象。"""

    started = perf_counter()
    cases = load_labels(labels_path)
    results = EvaluationRunner(data_dir).run(cases) if cases else []
    metrics = compute_metrics(results)
    raw_hash = (
        hashlib.sha256(labels_path.read_bytes()).hexdigest()
        if labels_path.exists()
        else ""
    )
    return {
        "metadata": {
            "run_at": datetime.now(UTC).isoformat(),
            "system_version": config.get("system_version", "0.1.0"),
            "git_commit": _git_commit(),
            "model_version": "mock-deterministic"
            if settings.llm_mode == "mock"
            else settings.llm_model,
            "prompt_version": config.get(
                "prompt_version", "resume-extract-v1+jd-parse-v1"
            ),
            "rule_version": config.get("rule_version", "rules-v1"),
            "weight_version": config.get("weight_version", "weights-v1"),
            "dataset_hash": raw_hash,
            "data_dir": str(data_dir),
            "labels_file": str(labels_path),
            "sample_count": len(cases),
            "duration_ms": round((perf_counter() - started) * 1000, 2),
        },
        "metrics": metrics,
        "failures": metrics["failures"],
        "cases": results,
        "agent_evaluation": {
            "status": "not_run",
            "reason": (
                "固定 labels.jsonl 不含 Agent 用例；Agent 响应与工具耗时由 "
                "scripts/evaluate/measure_performance.py 单独采集"
            ),
        },
    }
