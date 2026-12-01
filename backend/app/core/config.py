from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    ENVIRONMENT: str = "development"
    PROJECT_NAME: str = "筑序 · 建筑资料云"
    API_PREFIX: str = "/api/v1"

    DATABASE_URL: str = "sqlite:///./zhuxu.db"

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

    # 可观测性
    METRICS_TOKEN: str = ""
    ALERT_WEBHOOK_URL: str = ""
    LOG_FORMAT: str = "text"  # text | json
    SLOW_REQUEST_MS: int = 1000
    JOB_STALE_MINUTES: int = 30

    RATE_LIMIT_PER_MINUTE: int = 300
    CORS_ORIGINS: str = "*"

    # 生产环境首次管理员初始化令牌；未配置时生产环境拒绝首个用户注册，防止公网抢占管理员。
    BOOTSTRAP_ADMIN_TOKEN: str = ""
    # 刷新令牌被重放时是否撤销该用户全部会话（默认开启）
    REVOKE_SESSIONS_ON_REFRESH_REUSE: bool = True


@lru_cache()
def get_settings() -> Settings:
    s = Settings()
    if s.ENVIRONMENT == "production":
        if s.SECRET_KEY.startswith("dev-only"):
            raise RuntimeError("生产环境必须配置安全的 SECRET_KEY")
        if s.CORS_ORIGINS.strip() == "*":
            raise RuntimeError("生产环境必须显式配置 CORS_ORIGINS（不允许 *）")
        if s.BOOTSTRAP_ADMIN_TOKEN and len(s.BOOTSTRAP_ADMIN_TOKEN) < 16:
            raise RuntimeError("生产环境 BOOTSTRAP_ADMIN_TOKEN 至少 16 个字符")
    return s


settings = get_settings()
