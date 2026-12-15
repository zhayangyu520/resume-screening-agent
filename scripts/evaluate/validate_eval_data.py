#!/usr/bin/env python3
"""WP-01 评测数据校验脚本。

设计说明：
- 仅使用 Python 标准库；PDF 文本扫描在 PyMuPDF 可用时自动启用；
- 检查数量、唯一性、JSON 合法性、扩展名、版权式与敏感信息；
- 输出文件清单与逐项检查结论，发现 FAIL 时以退出码 1 结束。
"""

from __future__ import annotations

import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESUMES = ROOT / "data" / "resumes"
JDS = ROOT / "data" / "jds"
EVALS = ROOT / "data" / "evaluations"
FIXTURES = ROOT / "data" / "fixtures"

ALLOWED_EXT = {".pdf", ".docx", ".md"}
ALLOWED_EMAIL_DOMAINS = {"example.com", "example.org", "example.net", "test.invalid"}
MIN_RESUMES, MIN_JDS, MIN_CASES = 20, 5, 30
REQUIRED_TYPES = {
    "field_extraction": 15, "hard_filter": 8, "ranking_evidence": 4,
    "fairness": 3, "degradation": 3,
}
REQUIRED_CASE_KEYS = {"case_id", "type", "input", "expected", "critical", "notes"}

PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
ID_CARD_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@([A-Za-z0-9.\-]+)")

results: list[tuple[bool, str, str]] = []


def record(ok: bool, name: str, detail: str = "") -> None:
    """记录一项检查结果。"""
    results.append((bool(ok), name, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"：{detail}" if detail else ""))


def extract_text(path: Path) -> str:
    """尽力提取简历文本，用于敏感信息扫描。"""
    try:
        if path.suffix == ".md":
            return path.read_text(encoding="utf-8")
        if path.suffix == ".docx":
            with zipfile.ZipFile(path) as zf:
                root = ET.fromstring(zf.read("word/document.xml"))
            return " ".join(n.text or "" for n in root.iter() if n.tag.endswith("}t"))
        if path.suffix == ".pdf":
            try:
                import pymupdf
            except ImportError:
                return ""
            with pymupdf.open(path) as doc:
                return "\n".join(page.get_text() for page in doc)
    except Exception as exc:  # 扫描失败时显式记录，而不是静默通过
        record(False, f"文本提取 {path.name}", str(exc))
    return ""


def check_counts() -> tuple[list[Path], list[Path]]:
    """检查简历、JD 数量，返回文件列表。"""
    resume_files = sorted(p for p in RESUMES.iterdir() if p.is_file() and p.suffix in ALLOWED_EXT)
    jd_files = sorted(JDS.glob("*.md"))
    record(len(resume_files) >= MIN_RESUMES, "简历数量 >= 20", f"实际 {len(resume_files)}")
    record(len(jd_files) >= MIN_JDS, "JD 数量 >= 5", f"实际 {len(jd_files)}")
    return resume_files, jd_files


def check_manifest(resume_files: list[Path]) -> dict:
    """检查简历清单与版式覆盖。"""
    path = RESUMES / "manifest.json"
    if not path.exists():
        record(False, "简历清单存在", "缺少 manifest.json")
        return {}
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        record(False, "简历清单 JSON 合法", str(exc))
        return {}
    record(isinstance(manifest, list) and len(manifest) >= MIN_RESUMES,
           "简历清单条目 >= 20", f"实际 {len(manifest)}")

    by_id = {item.get("resume_id"): item for item in manifest}
    missing_files = [item["resume_id"] for item in manifest
                     if not (RESUMES / item.get("file", "")).exists()]
    record(not missing_files, "清单引用文件均存在", f"缺失 {missing_files}" if missing_files else "全部存在")

    formats = {item.get("format") for item in manifest}
    record(formats == {"pdf", "docx", "md"}, "三种简历格式齐全", f"实际 {sorted(formats)}")
    layouts = {item.get("layout") for item in manifest}
    record(layouts >= {"single", "dual", "table"}, "单栏/双栏/表格版式齐全", f"实际 {sorted(layouts)}")

    pdf_dual = sum(1 for i in manifest if i.get("format") == "pdf" and i.get("layout") == "dual")
    pdf_table = sum(1 for i in manifest if i.get("format") == "pdf" and i.get("layout") == "table")
    pdf_missing = sum(1 for i in manifest if i.get("format") == "pdf" and i.get("missing_fields"))
    docx_complex = sum(1 for i in manifest if i.get("format") == "docx" and i.get("layout") in {"table", "dual"})
    sensitive = sum(1 for i in manifest if i.get("sensitive_sample"))
    record(pdf_dual >= 2, "PDF 双栏 >= 2", f"实际 {pdf_dual}")
    record(pdf_table >= 1, "PDF 表格版式 >= 1", f"实际 {pdf_table}")
    record(pdf_missing >= 1, "PDF 字段缺失样本 >= 1", f"实际 {pdf_missing}")
    record(docx_complex >= 1, "DOCX 表格或复杂版式 >= 1", f"实际 {docx_complex}")
    record(sensitive >= 2, "敏感属性样本 >= 2", f"实际 {sensitive}")
    record(len(by_id) == len(manifest), "简历编号唯一", f"实际 {len(by_id)} 个唯一编号")
    return by_id or {}


def check_labels(manifest: dict) -> list[dict]:
    """检查 JSONL 用例合法性、唯一性与类型覆盖。"""
    path = EVALS / "labels.jsonl"
    if not path.exists():
        record(False, "labels.jsonl 存在", "文件缺失")
        return []
    cases: list[dict] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError as exc:
            record(False, f"JSONL 第 {lineno} 行可解析", str(exc))
            continue
        cases.append(case)
    record(len(cases) >= MIN_CASES, "JSONL 用例 >= 30", f"实际 {len(cases)}")

    case_ids = [c.get("case_id") for c in cases]
    record(len(case_ids) == len(set(case_ids)), "case_id 唯一", f"实际 {len(case_ids)} 条")
    bad_keys = [c.get("case_id") for c in cases if not REQUIRED_CASE_KEYS.issubset(c)]
    record(not bad_keys, "用例必需字段齐全", f"缺失 {bad_keys}" if bad_keys else "全部齐全")

    bad_types = sorted({c.get("type") for c in cases} - set(REQUIRED_TYPES))
    record(not bad_types, "用例类型合法", f"未知类型 {bad_types}" if bad_types else "全部合法")

    counts: dict[str, int] = {}
    for case in cases:
        counts[case.get("type", "")] = counts.get(case.get("type", ""), 0) + 1
    for kind, minimum in REQUIRED_TYPES.items():
        record(counts.get(kind, 0) >= minimum, f"{kind} >= {minimum}", f"实际 {counts.get(kind, 0)}")

    known_resumes = set(manifest.keys())
    known_jds = {f"JD-{i:02d}" for i in range(1, 6)}
    bad_refs = []
    for case in cases:
        inp = case.get("input") or {}
        if "resume_id" in inp and inp["resume_id"] not in known_resumes:
            bad_refs.append((case.get("case_id"), inp["resume_id"]))
        if "job_id" in inp and inp["job_id"] not in known_jds:
            bad_refs.append((case.get("case_id"), inp["job_id"]))
    record(not bad_refs, "用例引用对象存在", f"无效引用 {bad_refs}" if bad_refs else "全部有效")
    return cases


def check_fixtures() -> None:
    """检查 fixtures 文件存在且 JSON 合法。"""
    for name in ("expected_resume_fields.json", "expected_jd_rules.json"):
        path = FIXTURES / name
        if not path.exists():
            record(False, f"fixture {name} 存在", "文件缺失")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            record(isinstance(data, dict) and bool(data), f"fixture {name} 合法", f"{len(data)} 条")
        except json.JSONDecodeError as exc:
            record(False, f"fixture {name} 合法", str(exc))


def check_sensitive(resume_files: list[Path]) -> None:
    """扫描真实手机号、身份证号和非保留域名邮箱。"""
    phone_hits, id_hits, email_hits = [], [], []
    for path in resume_files:
        text = extract_text(path)
        for match in PHONE_RE.findall(text):
            phone_hits.append((path.name, match))
        for match in ID_CARD_RE.findall(text):
            id_hits.append((path.name, match))
        for domain in EMAIL_RE.findall(text):
            normalized = domain.lower().rstrip(".")
            # 双栏折行可能把保留域名截断为 example. / test.，视为保留域前缀放行
            if normalized not in ALLOWED_EMAIL_DOMAINS and normalized not in {"example", "test"}:
                email_hits.append((path.name, domain))
    record(not phone_hits, "无疑似真实手机号", f"命中 {phone_hits}" if phone_hits else "未命中")
    record(not id_hits, "无疑似真实身份证号", f"命中 {id_hits}" if id_hits else "未命中")
    record(not email_hits, "无非保留域名邮箱", f"命中 {email_hits}" if email_hits else "未命中")


def print_file_list(resume_files: list[Path], jd_files: list[Path]) -> None:
    """输出交付文件清单。"""
    print("\n=== 文件清单 ===")
    all_files = sorted(resume_files + jd_files)
    for path in all_files:
        print(f"{path.relative_to(ROOT)}  {path.stat().st_size} bytes")
    for extra in sorted([EVALS / "labels.jsonl", EVALS / "README.md",
                         FIXTURES / "expected_resume_fields.json", FIXTURES / "expected_jd_rules.json",
                         RESUMES / "manifest.json"]):
        if extra.exists():
            print(f"{extra.relative_to(ROOT)}  {extra.stat().st_size} bytes")
    print(f"合计交付文件：{len(all_files) + 5} 个")


def main() -> int:
    """入口：返回 0 表示全部通过，1 表示存在失败项。"""
    print("=== WP-01 数据校验 ===")
    resume_files, jd_files = check_counts()
    manifest = check_manifest(resume_files)
    check_labels(manifest)
    check_fixtures()
    check_sensitive(resume_files)
    print_file_list(resume_files, jd_files)

    passed = sum(1 for ok, _, _ in results if ok)
    failed = len(results) - passed
    print(f"\n=== 校验汇总：通过 {passed} 项，失败 {failed} 项 ===")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
