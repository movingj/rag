"""数据库连接与会话管理（PostgreSQL + pgvector）。"""

import logging
import threading
import time
from collections.abc import Iterator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import settings

logger = logging.getLogger("minirag.database")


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
    # 首次拿到会话前确保表结构就绪。部署到新库、或换了库之后，
    # 不用手动跑任何命令，第一个请求就会自动建表 / 补列 / 补索引。
    ensure_schema()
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

    以前这里是一份手写的 additions 清单，结果漏了 documents.dataset_id——
    用户升级后所有跟文档相关的接口都报 `column documents.dataset_id does not exist`。
    手工清单必然会漏，所以改成**按 ORM 定义自动对比**：models.py 里加了字段，
    下次启动就会自动 ALTER，不用再记着来登记一次。

    只补「缺的列」，不改类型、不删列、不碰约束——那是迁移工具的活。
    新列如果 NOT NULL 且无默认值，补列会失败（旧数据填不上），此时跳过并告警。
    """
    from app import models  # noqa: F401  确保模型已注册

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    with engine.begin() as conn:
        for table_name, table in Base.metadata.tables.items():
            if table_name not in existing_tables:
                continue  # 新表交给 create_all，这里只管旧表

            actual = {c["name"] for c in inspector.get_columns(table_name)}
            for column in table.columns:
                if column.name in actual:
                    continue

                col_type = column.type.compile(dialect=engine.dialect)
                ddl = f"ALTER TABLE {table_name} ADD COLUMN {column.name} {col_type}"

                default_sql = _column_default_sql(column)
                if default_sql is not None:
                    ddl += f" NOT NULL DEFAULT {default_sql}"
                elif not column.nullable:
                    # 旧表里已有数据时，加 NOT NULL 又没默认值必然失败。
                    # 但表是空的话可以安全加——早期版本的库通常就是空的。
                    rows = conn.execute(
                        text(f"SELECT EXISTS (SELECT 1 FROM {table_name})")
                    ).scalar()
                    if rows:
                        # 与其整个启动崩掉，不如跳过这一列并留下明确线索。
                        logger.warning(
                            "跳过补列 %s.%s：表里已有数据，NOT NULL 且无默认值无法回填。"
                            "请手动处理：先给该列一个默认值，或把它改成可空。",
                            table_name,
                            column.name,
                        )
                        continue
                    ddl += " NOT NULL"
                else:
                    ddl += " NULL"

                logger.info("补列：%s.%s（%s）", table_name, column.name, col_type)
                conn.execute(text(ddl))


def _column_default_sql(column) -> str | None:
    """把 ORM 列的 Python 默认值转成 SQL 字面量，供 ALTER TABLE 回填旧行。

    只处理标量默认值（字符串 / 数字 / 布尔）。`server_default` 直接用。
    callable 默认值（如 `default=_now`、`default=_uuid`）无法直接内联，
    返回 None 交给上层决定——这类列通常允许 NULL 或有 server_default。
    """
    if column.server_default is not None:
        arg = getattr(column.server_default, "arg", None)
        if arg is not None:
            # TextClause 取原文，其它直接转字符串
            return str(getattr(arg, "text", arg))

    default = column.default
    if default is None or getattr(default, "is_callable", False):
        return None

    value = getattr(default, "arg", None)
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        escaped = value.replace("'", "''")
        return f"'{escaped}'"
    return None


def _ensure_indexes() -> None:
    """给旧表补索引。

    `create_all` 只对**新建**的表建索引，旧表加了列之后
    `ix_documents_dataset_id` 这类索引仍然缺失，查询会走全表扫描。
    这里按 ORM 里声明的索引逐个检查，缺了就建（幂等）。
    """
    from app import models  # noqa: F401

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    for table_name, table in Base.metadata.tables.items():
        if table_name not in existing_tables:
            continue
        existing = {ix["name"] for ix in inspector.get_indexes(table_name)}
        for index in table.indexes:
            if index.name in existing:
                continue
            try:
                index.create(bind=engine)
                logger.info("补索引：%s", index.name)
            except Exception as e:  # noqa: BLE001
                # 索引建不出来不该让服务起不来，但要留下记录
                logger.warning("补索引 %s 失败：%s", index.name, e)


def init_db() -> None:
    from app import models  # noqa: F401  确保模型已注册

    _ensure_vector_extension()
    Base.metadata.create_all(bind=engine)
    _ensure_columns()
    _ensure_indexes()
    _verify_embedding_dim()


# ---------------------------------------------------------------------------
# 按需自动初始化
#
# 以前只在 FastAPI lifespan 里跑一次 init_db()，失败就记个 db_error 了事，
# 用户必须手动访问 /api/health/db?init=true 才能建表。部署到新库时这就很不友好。
#
# 现在改成「进程内首次用到数据库时自动建表」：
#   - 成功一次就缓存，后续请求零开销（只做一次布尔判断）；
#   - 失败不缓存，但有冷却时间，避免数据库不可达时每个请求都去重试；
#   - force=True（/api/health/db?init=true）跳过缓存和冷却，立即重试。
# ---------------------------------------------------------------------------

_schema_lock = threading.Lock()
_schema_ready = False
_schema_error: str | None = None
_schema_last_try = 0.0

# 失败后的冷却时间。数据库不可达时每个请求都重试会把日志刷爆，
# 也会让每个请求都多等一个连接超时。
_SCHEMA_RETRY_COOLDOWN = 15.0


def schema_state() -> dict:
    """给诊断接口看的结构状态。"""
    return {
        "ready": _schema_ready,
        "error": _schema_error,
    }


def ensure_schema(force: bool = False) -> None:
    """确保表结构是最新的，失败时抛异常。

    幂等：已经就绪就直接返回。并发请求下只有一个线程真正执行初始化，
    其余等待结果——否则多个请求同时 CREATE TABLE 会互相报 already exists。
    """
    global _schema_ready, _schema_error, _schema_last_try

    if _schema_ready and not force:
        return

    now = time.monotonic()
    if not force and _schema_error and (now - _schema_last_try) < _SCHEMA_RETRY_COOLDOWN:
        # 冷却期内不重试，直接抛出上次的原因，避免雪崩
        raise RuntimeError(_schema_error)

    with _schema_lock:
        # 拿到锁后再确认一次：等锁期间可能已被别的线程初始化好了
        if _schema_ready and not force:
            return

        _schema_last_try = time.monotonic()
        try:
            init_db()
        except Exception as e:  # noqa: BLE001
            _schema_ready = False
            _schema_error = f"{type(e).__name__}: {e}"
            logger.error("数据库结构初始化失败：%s", _schema_error, exc_info=True)
            raise
        else:
            _schema_ready = True
            _schema_error = None
            logger.info("数据库结构已就绪")
