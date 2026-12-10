"""FastAPI 应用入口。

启动：
    uvicorn app.main:app --reload
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from app.api import chat, datasets, documents, search, settings as settings_api, tools as tools_api
from app.config import settings
from app.database import SessionLocal, init_db
from app.services import runtime_config
from app.services.embedding import get_embedder
from app.services.llm import llm_configured

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
)
logger = logging.getLogger("minirag")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.config import describe_db_env, describe_db_source

    logger.info("=" * 56)
    logger.info(
        " 数据库    : %s（来自 %s）", settings.db_url_masked, describe_db_source()
    )
    if settings.vercel and describe_db_source() == "default":
        # 部署在 Vercel 却用了默认的 127.0.0.1，一定是没读到变量。
        # 把排查线索直接打到日志里，省得再猜。
        env_info = describe_db_env()
        logger.error(
            " 环境变量 DATABASE_URL 未生效！当前进程里没有找到它。"
            " 找到的数据库相关变量: %s；疑似拼错: %s",
            env_info["found"] or "无",
            env_info["other_db_like_vars"] or "无",
        )
        logger.error(
            " 请检查：1) 变量是否加在 Production 环境 "
            "2) 加完是否 Redeploy 3) Services 模式下是否只加到了 web 而不是 api"
        )

    # 初始化数据库。失败时**不要**让应用启动失败：
    # 否则所有接口统一返回 500，而真实原因埋在启动日志里，极难排查。
    # 这里记下错误，让 /api/health 和每个请求都能看到具体原因。
    try:
        init_db()
        app.state.db_error = None
    except Exception as e:  # noqa: BLE001
        app.state.db_error = f"{type(e).__name__}: {e}"
        logger.error("数据库初始化失败，服务仍会启动，但接口将不可用：%s", e)
        logger.error("详细堆栈：", exc_info=True)

    if app.state.db_error is None:
        # 数据库里保存的设置优先级高于 .env
        db = SessionLocal()
        try:
            applied = runtime_config.load_and_apply(db)
        finally:
            db.close()
        if applied:
            logger.info("已从数据库加载配置: %s", ", ".join(applied))

    embedder = await get_embedder()
    logger.info("=" * 56)
    logger.info(" %s 已启动", settings.app_name)
    logger.info(" Embedding : %s", embedder.name)
    logger.info(
        " LLM       : %s",
        f"{settings.chat_model} ({settings.api_base})" if llm_configured() else "未配置，使用抽取式兜底",
    )
    logger.info(" 检索模式  : %s", settings.retrieval_mode)
    logger.info(" 控制台    : /         （默认 http://127.0.0.1:8000/）")
    logger.info(" 接口文档  : /docs")
    logger.info("=" * 56)
    yield


app = FastAPI(
    title="MiniRAG",
    description="一个尽量简洁的 RAG 系统：知识库 + 混合检索 + 流式问答",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(datasets.router)
app.include_router(documents.router)
app.include_router(search.router)
app.include_router(chat.router)
app.include_router(settings_api.router)
app.include_router(tools_api.router)


@app.get("/api/health")
async def health():
    embedder = await get_embedder()
    return {
        "status": "ok",
        "app": settings.app_name,
        "embedding": embedder.name,
        "llm_configured": llm_configured(),
        "chat_model": settings.chat_model if llm_configured() else None,
        "retrieval_mode": settings.retrieval_mode,
        "rerank": (
            "local"
            if settings.rerank_enabled and settings.rerank_provider.strip().lower() == "local"
            else settings.rerank_model
            if settings.rerank_enabled
            else None
        ),
        "rerank_provider": settings.rerank_provider if settings.rerank_enabled else None,
        # 启动时数据库初始化失败的原因。非 None 说明接口会大面积失败，
        # 具体原因直接看这里，不用去翻 Vercel 日志。
        "db_error": getattr(app.state, "db_error", None),
    }


@app.get("/api/health/boot", tags=["health"])
def health_boot():
    """不需要数据库的启动自检：确认依赖装好了、入口能加载。

    线上报 `ModuleNotFoundError: No module named 'fastapi'` 时，
    这个接口能返回 200 就说明依赖正常；整个 500 则是依赖没装上。
    它不碰数据库，所以数据库挂了也能访问。
    """
    import sys

    modules = {}
    for name in ("fastapi", "sqlalchemy", "psycopg", "pgvector", "numpy"):
        try:
            mod = __import__(name)
            modules[name] = getattr(mod, "__version__", "ok")
        except Exception as e:  # noqa: BLE001
            modules[name] = f"MISSING ({type(e).__name__})"

    return {
        "python": sys.version.split()[0],
        "modules": modules,
        "vercel": settings.vercel,
        "data_dir": str(settings.data_dir),
        "data_dir_writable": settings.data_dir.exists(),
        "db_error": getattr(app.state, "db_error", None),
        "db_source": __import__("app.config", fromlist=["x"]).describe_db_source(),
    }


@app.get("/api/health/db", tags=["health"])
def health_db():
    """诊断当前实际连的是哪个数据库、配置来自哪里。

    排查「明明配了 DATABASE_URL 却没生效」时先看这个接口：
    它同时返回脱敏 DSN、来源（env / .env / default）、数据库名和真实连通性。
    注意它不会返回密码。
    """
    from sqlalchemy import text

    from app.config import describe_db_env, describe_db_source
    from app.database import DATABASE_URL, engine

    info: dict = {
        "dsn": settings.db_url_masked,
        "source": describe_db_source(),
        "vercel": settings.vercel,
        # 环境里实际存在哪些数据库相关变量（值已脱敏）
        "env": describe_db_env(),
    }
    try:
        with engine.connect() as conn:
            version, database, user = conn.execute(
                text("SELECT version(), current_database(), current_user")
            ).one()
        info.update(
            connected=True,
            database=database,
            user=user,
            server=str(version).split(",")[0],
        )
    except Exception as e:  # noqa: BLE001
        info.update(connected=False, error=str(e)[:300])

    # 这里单独打印一次未脱敏的驱动前缀，方便确认 psycopg 已就位
    info["driver"] = DATABASE_URL.split("://", 1)[0] if "://" in DATABASE_URL else ""
    return info


@app.get("/", include_in_schema=False)
async def index():
    """后端不提供页面，只把根路径指向前端。

    以前这里挂过一份单文件 HTML，结果两个前端并存——打开 8000 看到的是旧版，
    找不到新功能。现在只保留 Next.js 一个前端。
    """
    if settings.frontend_url:
        return RedirectResponse(settings.frontend_url, status_code=307)
    return {
        "app": settings.app_name,
        "docs": "/docs",
        "frontend": "未配置，请访问 Next.js 开发服务器（默认 http://127.0.0.1:3000）",
    }
