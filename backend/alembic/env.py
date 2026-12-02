from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, engine_from_config, pool

from app.core.config import settings
from app.core.database import Base
from app import models  # noqa: F401  确保所有模型已注册到元数据

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
# ConfigParser 会对 % 做插值；DATABASE_URL 中的百分号编码（如密码 @ → %40）
# 必须转义，否则生产环境执行 alembic 时会在连接前直接失败。
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(
        url=settings.DATABASE_URL, target_metadata=target_metadata,
        literal_binds=True, dialect_opts={"paramstyle": "named"},
        compare_type=True, render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = create_engine(settings.DATABASE_URL, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata,
            compare_type=True, render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
