"""数据库连接与会话管理（PostgreSQL + pgvector）。"""

from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import settings


def _normalize_dsn(url: str) -> str:
    """把标准 DSN 补上 psycopg 驱动前缀，并清掉常见的粘贴污染。

    这样 .env / Vercel 环境变量里可以直接粘
    `postgresql://user:pass@host:5432/db`，不用记 SQLAlchemy 的 `+psycopg` 写法。
    """
    cleaned = (url or "").strip().strip("'\"").strip()
    # 多行粘贴时只取第一行
    if "\n" in cleaned:
        cleaned = cleaned.splitlines()[0].strip()
    if cleaned.startswith("postgresql://"):
        return cleaned.replace("postgresql://", "postgresql+psycopg://", 1)
    if cleaned.startswith("postgres://"):
        return cleaned.replace("postgres://", "postgresql+psycopg://", 1)
    return cleaned


DATABASE_URL = _normalize_dsn(settings.database_url)

# Serverless 每次调用都是短生命周期，连接池会留下闲置连接。
# Vercel 下改用 NullPool，用完即关；本地仍复用连接池。
engine_kwargs: dict = {
    "pool_pre_ping": True,
    "pool_recycle": settings.db_pool_recycle,
}
if settings.vercel:
    engine_kwargs["poolclass"] = NullPool
else:
    engine_kwargs.update(pool_size=settings.db_pool_size, max_overflow=10)

engine = create_engine(DATABASE_URL, **engine_kwargs)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _current_vector_dim() -> str | None:
    sql = text(
        """
        SELECT format_type(a.atttypid, a.atttypmod)
        FROM pg_attribute a
        WHERE a.attrelid = 'chunks'::regclass
          AND a.attname = 'embedding'
          AND NOT a.attisdropped
        """
    )
    with engine.connect() as conn:
        return conn.execute(sql).scalar()


def _verify_embedding_dim() -> None:
    """向量列维度必须和 embedding 模型一致，否则插入时会在数据库层报错。

    这里提前检查并给出可执行的修复指引，避免用户看到晦涩的 psycopg 异常。
    """
    actual = _current_vector_dim()
    if not actual:
        return
    expected = f"vector({settings.embedding_dim})"
    if actual != expected:
        raise RuntimeError(
            f"向量维度不匹配：数据库列是 {actual}，配置是 {expected}。\n"
            f"两种修复方式：\n"
            f"  1) 把 .env 里的 EMBEDDING_DIM 改成 {actual.replace('vector(', '').rstrip(')')}\n"
            f"  2) 重建表：DROP TABLE chunks; 然后重启服务（已上传文档需要重新索引）"
        )


def _ensure_vector_extension() -> None:
    """确保 pgvector 可用。

    CREATE EXTENSION 需要超级用户权限，业务账号通常没有。所以这里先尝试创建，
    失败就检查扩展是否已存在——只要 DBA 事先装好了，普通账号照样能用。
    """
    with engine.connect() as conn:
        try:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            conn.commit()
        except Exception:
            conn.rollback()

        ok = conn.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        ).scalar()

    if not ok:
        raise RuntimeError(
            "数据库缺少 pgvector 扩展，且当前账号无权创建。\n"
            "请用超级用户执行一次：\n"
            f"  psql \"{settings.database_url}\" -c 'CREATE EXTENSION vector;'"
        )


def _ensure_columns() -> None:
    """给已存在的旧表补列。create_all 只会建新表，不会 ALTER 旧表。

    新增字段时在这里登记一次即可，避免用户手动改库。
    """
    additions = [
        ("chat_messages", "dataset_ids", "VARCHAR(512) NOT NULL DEFAULT ''"),
    ]
    with engine.begin() as conn:
        for table, column, ddl in additions:
            exists = conn.execute(
                text(
                    "SELECT 1 FROM information_schema.columns "
                    "WHERE table_name = :t AND column_name = :c"
                ),
                {"t": table, "c": column},
            ).scalar()
            if not exists:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


def init_db() -> None:
    from app import models  # noqa: F401  确保模型已注册

    _ensure_vector_extension()
    Base.metadata.create_all(bind=engine)
    _ensure_columns()
    _verify_embedding_dim()
