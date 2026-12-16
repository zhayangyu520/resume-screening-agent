"""WP-11 评测入口：运行固定 50 条评测集并生成 latest.json / latest.csv / latest.md。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from evaluation.config import load_config  # noqa: E402
from evaluation.report import write_reports  # noqa: E402
from evaluation.runner import run_evaluation  # noqa: E402


def _resolve(path_value: str | Path, root: Path) -> Path:
    path = Path(path_value)
    return path if path.is_absolute() else root / path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--config",
        type=Path,
        default=ROOT / "evaluation" / "configs" / "eval_config.yaml",
    )
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--labels", type=Path, default=None)
    parser.add_argument("--reports-dir", type=Path, default=None)
    args = parser.parse_args()

    config = load_config(args.config)
    data_dir = args.data_dir or _resolve(config.get("data_dir", "data"), ROOT)
    labels_path = args.labels or _resolve(
        config.get("labels_file", "data/evaluations/labels.jsonl"), ROOT
    )
    reports_dir = args.reports_dir or _resolve(
        config.get("reports_dir", "evaluation/reports"), ROOT
    )
    report = run_evaluation(data_dir, labels_path, config)
    paths = write_reports(report, reports_dir)
    metrics = report["metrics"]
    summary = {
        "total_cases": metrics["total_cases"],
        "passed_cases": metrics["passed_cases"],
        "failed_cases": metrics["failed_cases"],
        "overall_accuracy": metrics["overall_accuracy"],
        "by_type": metrics["by_type"],
        "reports": {key: str(value) for key, value in paths.items()},
    }
    print(
        "EVALUATION_COMPLETE " + json.dumps(summary, ensure_ascii=False, sort_keys=True)
    )


if __name__ == "__main__":
    main()
