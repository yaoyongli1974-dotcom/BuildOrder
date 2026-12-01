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

    RATE_LIMIT_PER_MINUTE: int = 300
    CORS_ORIGINS: str = "*"


@lru_cache()
def get_settings() -> Settings:
    s = Settings()
    if s.ENVIRONMENT == "production":
        if s.SECRET_KEY.startswith("dev-only"):
            raise RuntimeError("生产环境必须配置安全的 SECRET_KEY")
        if s.CORS_ORIGINS.strip() == "*":
            raise RuntimeError("生产环境必须显式配置 CORS_ORIGINS（不允许 *）")
    return s


settings = get_settings()
