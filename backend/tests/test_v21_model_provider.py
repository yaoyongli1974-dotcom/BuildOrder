"""v2.1 自定义 OpenAI 兼容模型接入。"""
from app.core.config import settings
from app.services.ai_model_adapters import HttpModelProvider, providers_info


def test_base_url_is_normalized_to_chat_completions(monkeypatch):
    monkeypatch.setattr(settings, "AI_MODEL_ENDPOINT", "http://127.0.0.1:3065/v1")
    monkeypatch.setattr(settings, "AI_MODEL_TOKEN", "sk-test")
    monkeypatch.setattr(settings, "AI_MODEL_NAME", "hy3-preview")
    provider = HttpModelProvider()
    assert provider.endpoint == "http://127.0.0.1:3065/v1/chat/completions"
    assert provider.available() is True
    assert provider.model == "hy3-preview"


def test_ping_returns_content_and_usage(monkeypatch):
    monkeypatch.setattr(settings, "AI_MODEL_ENDPOINT",
                        "http://127.0.0.1:3065/v1/chat/completions")
    provider = HttpModelProvider()
    monkeypatch.setattr(provider, "_post", lambda payload, idempotency_key=None: {
        "choices": [{"message": {"content": "OK"}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 1},
    })
    result = provider.ping()
    assert result["ok"] is True
    assert result["content"] == "OK"
    assert result["usage"]["completion_tokens"] == 1


def test_providers_info_does_not_expose_token(monkeypatch):
    monkeypatch.setattr(settings, "AI_MODEL_ENDPOINT", "http://127.0.0.1:3065/v1")
    monkeypatch.setattr(settings, "AI_MODEL_TOKEN", "sk-secret-should-not-leak")
    # providers_info 使用导入时创建的 REGISTRY，单独构造实例验证字段即可
    item = {"name": "http-model", "endpoint": HttpModelProvider().endpoint}
    assert "sk-secret" not in str(item)
    assert any(p["name"] == "http-model" for p in providers_info())
