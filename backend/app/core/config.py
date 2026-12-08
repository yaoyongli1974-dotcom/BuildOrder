from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    ENVIRONMENT: str = "development"
    PROJECT_NAME: str = "筑序 · 建筑资料云"
    API_PREFIX: str = "/api/v1"

    DATABASE_URL: str = "sqlite:///./zhuxu.db"
    # 多 worker 部署时每个进程独立连接池；总连接数 ≈ WEB_CONCURRENCY × (DB_POOL_SIZE + DB_MAX_OVERFLOW)。
    # 默认 5+5，8 worker 约 80 个连接，需低于 PostgreSQL max_connections 并预留运维余量。
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5
    DB_POOL_TIMEOUT: int = 30
    DB_STATEMENT_TIMEOUT_MS: int = 30000
    DB_LOCK_TIMEOUT_MS: int = 5000

    SECRET_KEY: str = "dev-only-change-me-before-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    UPLOAD_DIR: str = "./uploads"
    MAX_UPLOAD_SIZE: int = 20 * 1024 * 1024
    MAX_IMPORT_ROWS: int = 5000
    MAX_IMPORT_COLS: int = 200

    # 文件存储后端：local（默认，兼容 v1.2）| s3（S3/兼容对象存储，需 boto3）
    STORAGE_BACKEND: str = "local"
    S3_ENDPOINT: str = ""
    S3_BUCKET: str = ""
    S3_ACCESS_KEY: str = ""
    S3_SECRET_KEY: str = ""
    S3_REGION: str = ""
    S3_SERVER_SIDE_ENCRYPTION: str = ""

    # 可观测性
    METRICS_TOKEN: str = ""
    ALERT_WEBHOOK_URL: str = ""
    LOG_FORMAT: str = "text"  # text | json
    SLOW_REQUEST_MS: int = 1000
    JOB_STALE_MINUTES: int = 30

    RATE_LIMIT_PER_MINUTE: int = 300
    # 仅供部署脚本/文档引用：uvicorn/gunicorn worker 数，不参与应用逻辑。
    WEB_CONCURRENCY: int = 1
    CORS_ORIGINS: str = "*"
    # 仅当应用部署在可信反向代理之后时开启；否则客户端可伪造 X-Forwarded-For。
    TRUST_PROXY_HEADERS: bool = False

    # 支付回调 HMAC 密钥：沙箱/模拟渠道同样必须验签；生产必须配置高强度随机值。
    PAYMENT_WEBHOOK_SECRET: str = ""
    # 生产环境默认禁用 sandbox/mock 渠道，防止零成本伪造支付开通权益。
    # 仅 staging/验收环境在明确知情时可临时设为 true；生产必须保持 false。
    ALLOW_SANDBOX_PAYMENTS: bool = False

    # v1.6.0 外部支付渠道沙箱适配器（不是本地 mock）：
    # 配置后通过真实 HTTP 调用渠道沙箱，使用带时间戳的 HMAC 验签防重放。
    # 未配置时渠道不可用，REAL PAYMENT 必须标记 NOT VERIFIED，禁止伪造通过。
    PAYMENT_EXTERNAL_SANDBOX_ENABLED: bool = False
    PAYMENT_EXTERNAL_SANDBOX_BASE_URL: str = ""
    PAYMENT_EXTERNAL_SANDBOX_API_KEY: str = ""
    PAYMENT_EXTERNAL_SANDBOX_WEBHOOK_SECRET: str = ""
    PAYMENT_EXTERNAL_SANDBOX_TIMEOUT_SECONDS: int = 15
    # 回调时间戳允许的时钟偏差；超出即拒绝，防止重放旧通知。
    PAYMENT_WEBHOOK_TOLERANCE_SECONDS: int = 300

    # 生产默认不暴露 /docs、/redoc、/openapi.json；仅显式开启时暴露。
    ENABLE_API_DOCS: bool = False
    # 安全响应头（API 默认 CSP 为 default-src 'none'，由前端 Nginx 单独配置页面 CSP）。
    SECURITY_HEADERS_ENABLED: bool = True

    # v1.5.6 AI 调用可靠性与计费（费用单位：micro-cents，1 分 = 1_000_000 micros）。
    # OpenAI 兼容模型接入。ENDPOINT 可填基础地址（.../v1）或完整 chat/completions 地址。
    AI_MODEL_PROVIDER: str = "local-rules"
    AI_MODEL_ENDPOINT: str = ""
    AI_MODEL_TOKEN: str = ""
    AI_MODEL_NAME: str = "gpt-4o-mini"
    AI_MODEL_MAX_ATTEMPTS: int = 3
    AI_RETRY_BASE_SECONDS: float = 0.5
    AI_RETRY_MAX_SECONDS: float = 8.0
    AI_TIMEOUT_SECONDS: int = 20
    AI_CIRCUIT_FAILURE_THRESHOLD: int = 5
    AI_CIRCUIT_RESET_SECONDS: int = 60
    AI_MAX_CONCURRENCY: int = 4
    AI_RATE_LIMIT_PER_MINUTE: int = 120
    AI_DAILY_BUDGET_MICROS: int = 5_000_000_000
    AI_MONTHLY_BUDGET_MICROS: int = 50_000_000_000
    AI_USER_DAILY_BUDGET_MICROS: int = 500_000_000
    AI_DEFAULT_INPUT_PRICE_MICROS_PER_1K: int = 30_000
    AI_DEFAULT_OUTPUT_PRICE_MICROS_PER_1K: int = 60_000

    # 生产环境首次管理员初始化令牌；未配置时生产环境拒绝首个用户注册，防止公网抢占管理员。
    BOOTSTRAP_ADMIN_TOKEN: str = ""
    # 刷新令牌被重放时是否撤销该用户全部会话（默认开启）
    REVOKE_SESSIONS_ON_REFRESH_REUSE: bool = True

    # v1.5.2 浏览器会话：登录/刷新时同时下发 HttpOnly Cookie，前端可不再持久化令牌。
    # Bearer 头始终保留，API 客户端兼容性不受影响。
    AUTH_COOKIE_ENABLED: bool = True
    AUTH_COOKIE_SECURE: bool = False  # 生产环境自动强制为 True
    AUTH_COOKIE_SAMESITE: str = "lax"  # lax | strict | none
    AUTH_COOKIE_DOMAIN: str = ""
    AUTH_ACCESS_COOKIE: str = "zhuxu_access"
    AUTH_REFRESH_COOKIE: str = "zhuxu_refresh"
    AUTH_CSRF_COOKIE: str = "zhuxu_csrf"
    AUTH_CSRF_HEADER: str = "X-CSRF-Token"


def validate_production_settings(s: Settings) -> None:
    """生产配置 fail-closed 校验；独立函数便于安全回归测试。"""
    if s.ENVIRONMENT != "production":
        return
    weak = ("change_me", "change-me", "changeme", "dev-only", "example",
            "placeholder", "supersecret", "your-secret")
    key = (s.SECRET_KEY or "").strip()
    if len(key) < 32 or any(token in key.lower() for token in weak):
        raise RuntimeError(
            "生产环境必须配置至少 32 字符且非占位符的 SECRET_KEY"
            "（例如 openssl rand -hex 32）")
    if s.CORS_ORIGINS.strip() == "*":
        raise RuntimeError("生产环境必须显式配置 CORS_ORIGINS（不允许 *）")
    token = (s.BOOTSTRAP_ADMIN_TOKEN or "").strip()
    if token and (len(token) < 24 or any(t in token.lower() for t in weak)):
        raise RuntimeError(
            "生产环境 BOOTSTRAP_ADMIN_TOKEN 必须是至少 24 字符的非占位符随机值")
    if token and len(set(token)) < 8:
        raise RuntimeError("生产环境 BOOTSTRAP_ADMIN_TOKEN 熵过低")
    if s.AUTH_COOKIE_SAMESITE.lower() not in {"lax", "strict", "none"}:
        raise RuntimeError("AUTH_COOKIE_SAMESITE 仅允许 lax/strict/none")
    if s.AUTH_COOKIE_SAMESITE.lower() == "none" and not (
            s.AUTH_COOKIE_SECURE or s.ENVIRONMENT == "production"):
        raise RuntimeError(
            "AUTH_COOKIE_SAMESITE=none 时必须显式设置 AUTH_COOKIE_SECURE=true")
    pay_secret = (s.PAYMENT_WEBHOOK_SECRET or "").strip()
    if len(pay_secret) < 32 or any(
        bad in pay_secret.lower() for bad in weak + ("sandbox", "mock", "test")
    ):
        raise RuntimeError(
            "生产环境必须配置至少 32 字符、非占位符的 PAYMENT_WEBHOOK_SECRET"
            "（例如 openssl rand -hex 32）")
    if not s.SECURITY_HEADERS_ENABLED:
        raise RuntimeError("生产环境禁止关闭 SECURITY_HEADERS_ENABLED")
    if s.ENABLE_API_DOCS:
        raise RuntimeError("生产环境禁止暴露 /docs、/redoc、/openapi.json")
    # 生产环境绝不允许沙箱/模拟渠道开通权益；staging 才可使用。
    if s.ALLOW_SANDBOX_PAYMENTS:
        raise RuntimeError("生产环境禁止启用 ALLOW_SANDBOX_PAYMENTS")
    if s.PAYMENT_EXTERNAL_SANDBOX_ENABLED:
        raise RuntimeError("生产环境禁止启用外部支付沙箱渠道")


@lru_cache()
def get_settings() -> Settings:
    s = Settings()
    if s.ALGORITHM not in {"HS256", "HS384", "HS512"}:
        raise RuntimeError("ALGORITHM 仅允许 HS256/HS384/HS512")
    validate_production_settings(s)
    return s


settings = get_settings()
