"""pytest 共享夹具：独立库 + TestClient。"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import seed
import app.db as dbmod


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("数据目录", str(tmp_path))
    dbmod.数据目录 = Path(tmp_path)
    dbmod.库路径 = Path(tmp_path) / "影卷.db"
    seed.初始化库()
    from app.main import app
    return TestClient(app)
