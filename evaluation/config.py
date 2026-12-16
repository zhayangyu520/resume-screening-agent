"""评测配置加载：读取 YAML 配置并校验路径。"""

from __future__ import annotations

from pathlib import Path

import yaml


class EvaluationConfigError(ValueError):
    """评测配置格式错误。"""


def load_config(path: Path) -> dict:
    """读取 YAML 配置文件，返回字典。"""

    if not path.exists():
        raise EvaluationConfigError(f"评测配置不存在：{path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise EvaluationConfigError(f"评测配置无法解析：{exc}") from exc
    if not isinstance(data, dict):
        raise EvaluationConfigError("评测配置必须是 YAML 对象")
    return data
