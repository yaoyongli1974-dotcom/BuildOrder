"""可插拔支付适配器：本地沙箱、模拟渠道与 v1.6.0 外部渠道沙箱。

所有金额均为整数分。入站回调必须先验签，再解析为结构化事件；
验签失败、时间戳过期或结构非法一律拒绝，绝不因为「前端显示支付成功」而开通权益。

外部渠道适配器通过真实 HTTP 调用渠道沙箱（不是进程内 mock），
并要求 `X-Payment-Timestamp` + HMAC(`timestamp.body`) 双重校验以抵御重放。
未配置凭证时渠道不可用，只能出具 NOT VERIFIED 结论。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.parse
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.config import settings
from app.core.errors import err

DEV_WEBHOOK_SECRET = "sandbox-webhook-secret-for-local-tests-only-change-me"
EXTERNAL_SANDBOX = "external-sandbox"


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


class ExternalSandboxProvider(HmacSignedProvider):
    """真实外部渠道沙箱适配器（HTTP 契约版）。

    契约：
    - POST {base_url}/payments 创建支付，返回 provider_payment_no/checkout；
    - POST {base_url}/refunds 发起退款；
    - 回调头 `X-Payment-Timestamp`（Unix 秒）与 `X-Payment-Signature`
      （`sha256=HMAC_SHA256(secret, f"{timestamp}." + raw_body)`）。
    超时抛出 TimeoutError，由业务层落库为 unknown 并保留资金占用；
    5xx/网络错误抛出 ProviderUnavailable，绝不猜测成功。
    """

    def __init__(self) -> None:
        super().__init__(EXTERNAL_SANDBOX)

    @property
    def configured(self) -> bool:
        return bool(settings.PAYMENT_EXTERNAL_SANDBOX_ENABLED
                    and settings.PAYMENT_EXTERNAL_SANDBOX_BASE_URL.strip()
                    and settings.PAYMENT_EXTERNAL_SANDBOX_API_KEY.strip())

    @property
    def secret(self) -> bytes:
        value = (settings.PAYMENT_EXTERNAL_SANDBOX_WEBHOOK_SECRET
                 or settings.PAYMENT_WEBHOOK_SECRET
                 or (DEV_WEBHOOK_SECRET if settings.ENVIRONMENT != "production" else ""))
        if not value:
            err(503, "PAYMENT_PROVIDER_MISCONFIGURED", "外部支付沙箱回调密钥未配置")
        return value.encode("utf-8")

    def _base_url(self) -> str:
        base = (settings.PAYMENT_EXTERNAL_SANDBOX_BASE_URL or "").strip().rstrip("/")
        parsed = urllib.parse.urlsplit(base)
        if not base or parsed.scheme not in {"http", "https"} or not parsed.netloc:
            err(503, "PAYMENT_PROVIDER_MISCONFIGURED", "外部支付沙箱地址未配置")
        if parsed.username or parsed.password:
            err(503, "PAYMENT_PROVIDER_MISCONFIGURED", "外部支付沙箱地址不得包含凭证")
        if settings.ENVIRONMENT == "production" and parsed.scheme != "https":
            err(503, "PAYMENT_PROVIDER_MISCONFIGURED", "生产外部支付沙箱必须使用 HTTPS")
        return base

    def _post(self, path: str, payload: dict[str, Any],
              idempotency_key: str | None) -> tuple[int, dict[str, Any]]:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {settings.PAYMENT_EXTERNAL_SANDBOX_API_KEY}",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        try:
            response = httpx.post(
                self._base_url() + path,
                content=body,
                headers=headers,
                timeout=max(1, settings.PAYMENT_EXTERNAL_SANDBOX_TIMEOUT_SECONDS),
                follow_redirects=False,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            # 连接失败/超时属于「渠道结果未知」，不可落为已支付或已退款。
            raise TimeoutError(str(exc)) from exc

        if response.status_code >= 500:
            # 5xx 结果未知，上层必须按 unknown 处理并保留资金占用。
            raise TimeoutError(f"external payment provider {response.status_code}")
        if response.status_code >= 400:
            # 4xx 是确定的渠道拒绝。
            detail = response.text[:300]
            err(502, "PAYMENT_PROVIDER_REJECTED", "外部支付渠道拒绝请求",
                {"status": response.status_code, "detail": detail})
        try:
            data = json.loads(response.content or b"{}")
        except json.JSONDecodeError:
            err(502, "PAYMENT_PROVIDER_BAD_RESPONSE", "外部支付渠道返回非 JSON 响应")
        if not isinstance(data, dict):
            err(502, "PAYMENT_PROVIDER_BAD_RESPONSE", "外部支付渠道响应结构非法")
        return response.status_code, data

    def sign_with_timestamp(self, raw_body: bytes, timestamp: int | None = None) -> tuple[str, str]:
        ts = str(int(time.time()) if timestamp is None else int(timestamp))
        digest = hmac.new(self.secret, f"{ts}.".encode("utf-8") + raw_body,
                          hashlib.sha256).hexdigest()
        return ts, f"sha256={digest}"

    def verify_signature(self, raw_body: bytes, headers: dict[str, str]) -> bool:
        normalized = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        timestamp = normalized.get("x-payment-timestamp", "").strip()
        provided = normalized.get("x-payment-signature", "").strip()
        if not timestamp or not provided or not raw_body:
            return False
        try:
            ts = int(timestamp)
        except ValueError:
            return False
        if abs(int(time.time()) - ts) > max(1, settings.PAYMENT_WEBHOOK_TOLERANCE_SECONDS):
            return False
        digest = hmac.new(self.secret, f"{ts}.".encode("utf-8") + raw_body,
                          hashlib.sha256).hexdigest()
        return hmac.compare_digest(provided, f"sha256={digest}")

    def create_payment(self, *, payment_no: str, order_no: str, amount_cents: int,
                       currency: str, idempotency_key: str | None) -> PaymentIntent:
        if type(amount_cents) is not int or amount_cents <= 0:
            err(422, "PAYMENT_AMOUNT_INVALID", "支付金额必须为正整数分")
        _, data = self._post("/payments", {
            "payment_no": payment_no,
            "order_no": order_no,
            "amount_cents": amount_cents,
            "currency": currency,
        }, idempotency_key or payment_no)
        provider_no = str(data.get("provider_payment_no") or data.get("id") or "").strip()
        if not provider_no or len(provider_no) > 120:
            err(502, "PAYMENT_PROVIDER_BAD_RESPONSE", "外部支付渠道未返回有效支付号")
        raw_checkout = data.get("checkout") if isinstance(data.get("checkout"), dict) else data
        # 只向调用方返回收银台必要字段，避免把渠道内部字段/敏感信息透出到 API。
        allowed = {"checkout_url", "url", "expires_at", "status"}
        checkout = {k: v for k, v in raw_checkout.items() if k in allowed}
        return PaymentIntent(provider=self.name, provider_payment_no=provider_no,
                             checkout={**checkout, "provider": self.name,
                                       "mode": "external-sandbox"})

    def refund(self, *, payment_no: str, refund_no: str, amount_cents: int,
               reason: str) -> RefundResult:
        if type(amount_cents) is not int or amount_cents <= 0:
            err(422, "REFUND_AMOUNT_INVALID", "退款金额必须为正整数分")
        try:
            _, data = self._post("/refunds", {
                "payment_no": payment_no,
                "refund_no": refund_no,
                "amount_cents": amount_cents,
                "reason": reason[:200],
            }, refund_no)
        except TimeoutError:
            # 统一由 commerce_service 将 TimeoutError 落为 unknown。
            raise
        status = str(data.get("status") or "").lower()
        if status not in {"succeeded", "failed", "pending", "unknown"}:
            raise TimeoutError("外部支付渠道退款状态未知")
        provider_no = str(data.get("provider_refund_no") or data.get("id") or "").strip()
        if status == "succeeded" and not provider_no:
            raise TimeoutError("外部支付渠道退款成功但缺少退款号")
        return RefundResult(provider_refund_no=provider_no, status=status, detail=data)


REGISTRY: dict[str, PaymentProvider] = {
    "sandbox": HmacSignedProvider("sandbox"),
    "mock": HmacSignedProvider("mock"),
    EXTERNAL_SANDBOX: ExternalSandboxProvider(),
}


def sandbox_payments_allowed() -> bool:
    """sandbox/mock 仅允许在非生产或显式放行的验收环境使用。"""
    return settings.ENVIRONMENT != "production" or settings.ALLOW_SANDBOX_PAYMENTS


def external_sandbox_configured() -> bool:
    provider = REGISTRY[EXTERNAL_SANDBOX]
    return bool(getattr(provider, "configured", False))


def get_provider(name: str) -> PaymentProvider:
    normalized = (name or "").strip().lower()
    provider = REGISTRY.get(normalized)
    if provider is None:
        err(400, "PAYMENT_PROVIDER_UNSUPPORTED", "不支持的支付渠道",
            {"supported": supported_providers()})
    if settings.ENVIRONMENT == "production":
        if normalized == "mock":
            err(403, "PAYMENT_PROVIDER_DISABLED", "生产环境禁用模拟支付渠道")
        if normalized in {"sandbox", EXTERNAL_SANDBOX} and not settings.ALLOW_SANDBOX_PAYMENTS:
            err(403, "PAYMENT_PROVIDER_DISABLED",
                "生产环境禁用沙箱支付渠道；请接入并验证真实商户渠道")
    if normalized == EXTERNAL_SANDBOX and not external_sandbox_configured():
        err(503, "PAYMENT_PROVIDER_MISCONFIGURED",
            "外部支付沙箱未配置，REAL PAYMENT 不能判定通过")
    return provider


def supported_providers() -> list[str]:
    external = [EXTERNAL_SANDBOX] if external_sandbox_configured() else []
    if settings.ENVIRONMENT == "production":
        if not settings.ALLOW_SANDBOX_PAYMENTS:
            return []
        return ["sandbox", *external]
    return sorted(set(REGISTRY) - ({EXTERNAL_SANDBOX} - set(external)))


def payment_mode() -> str:
    providers = supported_providers()
    if not providers:
        return "unavailable"
    if any(p in ("sandbox", "mock", EXTERNAL_SANDBOX) for p in providers):
        return "sandbox"
    return "live"


def new_no(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:20]}"
