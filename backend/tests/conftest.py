from __future__ import annotations
import os
import tempfile

os.environ.setdefault("BARKLATCH_DB", os.path.join(tempfile.mkdtemp(), "barklatch_test.db"))

import pytest
from fastapi.testclient import TestClient

import app.db as dbmod
from app import seed
from app.main import app as fastapi_app
from app.services import generation


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "barklatch.db"
    monkeypatch.setattr(dbmod, "DB_PATH", db_path)
    seed.seed_if_empty()
    with TestClient(fastapi_app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture()
def board_id(client):
    return 1
