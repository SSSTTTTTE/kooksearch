import os
import tempfile

import pytest

from app.config import get_settings


@pytest.fixture(autouse=True)
def _force_temp_db_for_all_tests(monkeypatch):
    """强制所有测试使用独立临时数据库，避免污染本地部署数据。"""
    tmpdir = tempfile.mkdtemp(prefix="kooksearch_test_")
    monkeypatch.setenv("DATA_DIR", tmpdir)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmpdir}/app.sqlite3")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
