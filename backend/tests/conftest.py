"""测试环境默认关闭 Celery 派发，避免单元测试连接真实 Redis。"""

import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def _disable_task_dispatch(monkeypatch):
    monkeypatch.setattr(settings, "task_dispatch_enabled", False)
