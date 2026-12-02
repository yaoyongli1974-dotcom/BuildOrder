"""可插拔支付适配器：仅沙箱/模拟实现，不绑定任何真实支付平台。

所有金额均为整数分。入站回调必须先 HMAC 验签，再解析为结构化事件；
验签失败或结构非法一律拒绝，绝不因为「前端显示支付成功」而开通权益。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.config import settings
from app.core.errors import err

DEV_WEBHOOK_SECRET = "sandbox-webhook-secret-for-local-tests-only-change-me"


@dataclass(frozen=True)
class PaymentIntent:
    provider: str
    provider_payment_no: str
    checkout: dict[str, Any]


@dataclass(frozen=True)
class WebhookEnvelope:
    event_id: str
    event_type: str
    payment_no: str
    amount_cents: int
    currency: str
    status: str
    reason: str = ""
    provider_refund_no: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RefundResult:
    provider_refund_no: str
    status: str
    detail: dict[str, Any] = field(default_factory=dict)


class PaymentProvider(Protocol):
    name: str

    def create_payment(self, *, payment_no: str, order_no: str, amount_cents: int,
                       currency: str, idempotency_key: str | None) -> PaymentIntent: ...

    def verify_signature(self, raw_body: bytes, headers: dict[str, str]) -> bool: ...

    def parse_event(self, payload: dict[str, Any]) -> WebhookEnvelope: ...

    def refund(self, *, payment_no: str, refund_no: str, amount_cents: int,
               reason: str) -> RefundResult: ...


class HmacSignedProvider:
    """沙箱/模拟共用实现：HMAC-SHA256 验签 + 严格结构化事件。"""

    EVENT_TYPES = {"payment.succeeded", "payment.failed",
                   "refund.succeeded", "refund.failed"}

    def __init__(self, name: str):
        self.name = name

    @property
    def secret(self) -> bytes:
        value = settings.PAYMENT_WEBHOOK_SECRET or (
            DEV_WEBHOOK_SECRET if settings.ENVIRONMENT != "production" else "")
        if not value:
            err(503, "PAYMENT_PROVIDER_MISCONFIGURED", "支付回调密钥未配置")
        return value.encode("utf-8")

    def sign(self, raw_body: bytes) -> str:
        return "sha256=" + hmac.new(self.secret, raw_body, hashlib.sha256).hexdigest()

    def verify_signature(self, raw_body: bytes, headers: dict[str, str]) -> bool:
        normalized = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        provided = normalized.get("x-payment-signature", "")
        if not provided or not raw_body:
            return False
        expected = self.sign(raw_body)
        return hmac.compare_digest(provided, expected)

    def create_payment(self, *, payment_no: str, order_no: str, amount_cents: int,
                       currency: str, idempotency_key: str | None) -> PaymentIntent:
        if not isinstance(amount_cents, int) or amount_cents <= 0:
            err(422, "PAYMENT_AMOUNT_INVALID", "支付金额必须为正整数分")
        provider_no = f"{self.name}_{payment_no}"
        return PaymentIntent(
            provider=self.name,
            provider_payment_no=provider_no,
            checkout={
                "mode": "sandbox" if self.name == "sandbox" else "mock",
                "provider": self.name,
                "order_no": order_no,
                "payment_no": payment_no,
                "provider_payment_no": provider_no,
                "amount_cents": amount_cents,
                "currency": currency,
                "note": "模拟支付：权益仅可通过已验签的 webhook 开通，前端成功状态无效。",
            },
        )

    def parse_event(self, payload: dict[str, Any]) -> WebhookEnvelope:
        if not isinstance(payload, dict):
            raise ValueError("payload 必须是 JSON 对象")
        event_id = str(payload.get("id") or "").strip()
        event_type = str(payload.get("type") or "").strip()
        payment_no = str(payload.get("payment_no") or "").strip()
        if not event_id or len(event_id) > 120:
            raise ValueError("event id 缺失或过长")
        if event_type not in self.EVENT_TYPES:
            raise ValueError("不支持的事件类型")
        if not payment_no or len(payment_no) > 40:
            raise ValueError("payment_no 缺失或非法")
        amount = payload.get("amount_cents")
        if type(amount) is not int or amount < 0:
            raise ValueError("amount_cents 必须是非负整数")
        currency = str(payload.get("currency") or "CNY")
        if len(currency) > 8:
            raise ValueError("currency 非法")
        status = "succeeded" if event_type.endswith(".succeeded") else "failed"
        return WebhookEnvelope(
            event_id=event_id, event_type=event_type, payment_no=payment_no,
            amount_cents=amount, currency=currency, status=status,
            reason=str(payload.get("reason") or "")[:500],
            provider_refund_no=str(payload.get("refund_no") or "")[:120],
            raw=payload,
        )

    def refund(self, *, payment_no: str, refund_no: str, amount_cents: int,
               reason: str) -> RefundResult:
        if type(amount_cents) is not int or amount_cents <= 0:
            err(422, "REFUND_AMOUNT_INVALID", "退款金额必须为正整数分")
        return RefundResult(
            provider_refund_no=f"{self.name}_refund_{refund_no}",
            status="succeeded",
            detail={"mode": "sandbox", "payment_no": payment_no, "reason": reason[:200]},
        )


REGISTRY: dict[str, PaymentProvider] = {
    "sandbox": HmacSignedProvider("sandbox"),
    "mock": HmacSignedProvider("mock"),
}


def sandbox_payments_allowed() -> bool:
    """sandbox/mock 仅允许在非生产或显式放行的验收环境使用。"""
    return settings.ENVIRONMENT != "production" or settings.ALLOW_SANDBOX_PAYMENTS


def get_provider(name: str) -> PaymentProvider:
    normalized = (name or "").strip().lower()
    provider = REGISTRY.get(normalized)
    if provider is None:
        err(400, "PAYMENT_PROVIDER_UNSUPPORTED", "不支持的支付渠道",
            {"supported": sorted(REGISTRY)})
    if settings.ENVIRONMENT == "production":
        if normalized == "mock":
            err(403, "PAYMENT_PROVIDER_DISABLED", "生产环境禁用模拟支付渠道")
        if normalized == "sandbox" and not settings.ALLOW_SANDBOX_PAYMENTS:
            err(403, "PAYMENT_PROVIDER_DISABLED",
                "生产环境禁用沙箱支付渠道；请接入真实商户渠道或显式设置 "
                "ALLOW_SANDBOX_PAYMENTS=true 用于受控验收")
    return provider


def supported_providers() -> list[str]:
    if settings.ENVIRONMENT == "production":
        if not settings.ALLOW_SANDBOX_PAYMENTS:
            return []
        return ["sandbox"]
    return sorted(REGISTRY)


def payment_mode() -> str:
    providers = supported_providers()
    if not providers:
        return "unavailable"
    if any(p in ("sandbox", "mock") for p in providers):
        return "sandbox"
    return "live"


def new_no(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:20]}"
