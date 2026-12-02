"""v1.6.0 生产安全回归：响应头、生产配置 fail-closed、外部沙箱时间戳。"""
from __future__ import annotations

import pytest

from app.core.config import Settings, validate_production_settings
from app.core.middleware import SecurityHeadersMiddleware  # noqa: F401 - 导入即验证可加载


def _production_settings(**overrides):
    values = {
        "ENVIRONMENT": "production",
        "SECRET_KEY": "a" * 64,
        "CORS_ORIGINS": "https://app.example.com",
        "PAYMENT_WEBHOOK_SECRET": "b" * 64,
    }
    values.update(overrides)
    return Settings(**values)


def test_security_headers_on_api_response(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert "Strict-Transport-Security" not in response.headers


def test_docs_csp_allows_swagger_assets_in_development(client):
    response = client.get("/docs")
    assert response.status_code == 200
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]


def test_production_rejects_disabled_security_headers():
    with pytest.raises(RuntimeError, match="SECURITY_HEADERS_ENABLED"):
        validate_production_settings(_production_settings(SECURITY_HEADERS_ENABLED=False))


def test_production_rejects_external_sandbox_channel():
    with pytest.raises(RuntimeError, match="外部支付沙箱"):
        validate_production_settings(_production_settings(
            PAYMENT_EXTERNAL_SANDBOX_ENABLED=True,
            PAYMENT_EXTERNAL_SANDBOX_BASE_URL="https://sandbox.example.com",
            PAYMENT_EXTERNAL_SANDBOX_API_KEY="key",
            PAYMENT_EXTERNAL_SANDBOX_WEBHOOK_SECRET="c" * 64,
        ))


def test_production_rejects_sandbox_payment_flag():
    with pytest.raises(RuntimeError, match="ALLOW_SANDBOX_PAYMENTS"):
        validate_production_settings(_production_settings(ALLOW_SANDBOX_PAYMENTS=True))


def test_production_rejects_api_docs_exposure():
    with pytest.raises(RuntimeError, match="docs"):
        validate_production_settings(_production_settings(ENABLE_API_DOCS=True))


def test_production_accepts_hardened_settings():
    validate_production_settings(_production_settings())
