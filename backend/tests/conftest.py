import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_zhuxu.db")
# 测试套件请求量远高于单 IP 生产限流；避免用例间共享内存限流导致误报。
os.environ.setdefault("RATE_LIMIT_PER_MINUTE", "100000")

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.database import Base, engine


@pytest.fixture(autouse=True)
def _setup_db():
    """每个用例使用干净数据库，保证「首用户为系统管理员」前提成立。"""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def register(client, username):
    r = client.post("/api/v1/auth/register", json={
        "email": f"{username}@example.com", "username": username,
        "password": "StrongPass123!", "full_name": username,
    })
    assert r.status_code == 201, r.text
    return r.json()


def login(client, username):
    r = client.post("/api/v1/auth/login", json={"username": username, "password": "StrongPass123!"})
    assert r.status_code == 200, r.text
    return r.json()


def auth(token):
    return {"Authorization": f"Bearer {token}"}
