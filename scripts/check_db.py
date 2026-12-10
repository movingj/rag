"""检查当前 DATABASE_URL 是否可作为 MiniRAG 的 PostgreSQL 后端。

用法：
    .venv/bin/python scripts/check_db.py
    .venv/bin/python scripts/check_db.py --create-extension

脚本会脱敏打印 DSN，检查连通性、pgvector 扩展和 chunks.embedding 维度。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.config import describe_db_source, settings
from app.database import DATABASE_URL, engine


def main() -> int:
    parser = argparse.ArgumentParser(description="检查 MiniRAG 数据库连接")
    parser.add_argument(
        "--create-extension",
        action="store_true",
        help="尝试创建 pgvector 扩展（需要数据库账号有相应权限）",
    )
    args = parser.parse_args()

    masked = make_url(DATABASE_URL).render_as_string(hide_password=True)
    print(f"DSN: {masked}")
    print(f"来源: {describe_db_source()}")

    ok = True
    try:
        with engine.connect() as conn:
            version, database, user = conn.execute(
                text("SELECT version(), current_database(), current_user")
            ).one()
            print(f"连通性: OK · {str(version).split(',')[0]}")
            print(f"数据库: {database} · 用户: {user}")

            ext = conn.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            ).scalar()
            if ext:
                print(f"pgvector: 已安装 · {ext}")
            else:
                print("pgvector: 未安装")
                if args.create_extension:
                    try:
                        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
                        conn.commit()
                        print("pgvector: 创建成功")
                    except Exception as e:  # noqa: BLE001
                        conn.rollback()
                        ok = False
                        print(f"pgvector: 创建失败（当前账号可能无权限）: {e}")
                else:
                    ok = False
                    print(
                        "pgvector: 请让 DBA 执行一次 "
                        "CREATE EXTENSION IF NOT EXISTS vector;"
                    )

            try:
                actual = conn.execute(
                    text(
                        """
                        SELECT format_type(a.atttypid, a.atttypmod)
                        FROM pg_attribute a
                        WHERE a.attrelid = 'chunks'::regclass
                          AND a.attname = 'embedding'
                          AND NOT a.attisdropped
                        """
                    )
                ).scalar()
                expected = f"vector({settings.embedding_dim})"
                if not actual:
                    print("chunks.embedding: 表或列尚不存在（首次启动会自动创建）")
                elif actual == expected:
                    print(f"chunks.embedding: {actual} · 与 EMBEDDING_DIM 一致")
                else:
                    ok = False
                    print(
                        f"chunks.embedding: {actual} · 与配置 {expected} 不一致；"
                        "请调整 EMBEDDING_DIM 或重建向量表"
                    )
            except Exception:  # noqa: BLE001
                print("chunks.embedding: 表尚不存在（首次启动会自动创建）")
    except Exception as e:  # noqa: BLE001
        print(f"连通性: 失败 · {e}")
        return 1

    if ok:
        print("\n数据库检查通过 ✓")
        return 0

    print("\n数据库检查未通过 ✗")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
