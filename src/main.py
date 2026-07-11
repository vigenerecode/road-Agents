from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from sqlalchemy import text

from src.infra.minio_client import ensure_bucket_exists, get_minio_client
from src.infra.vector_store import check_vector_store_health, get_vector_store_status
from src.infra.neo4j_client import (
    check_neo4j_health,
    close_neo4j_driver,
    get_neo4j_driver,
)
from src.core.config import get_settings
from src.core.error_response import DEPENDENCY_ERROR_MESSAGE, get_trace_id
from src.middlewares.logging import LoggingMiddleware
from src.core.exceptions import register_exception_handlers
from src.core.logger import disable_uvicorn_access_log, setup_logger
from src.infra.database import engine
from src.infra.redis_cache import get_redis_client
from loguru import logger



# 使用上下文管理器感知项目的生命周期
from contextlib import asynccontextmanager
from src.api.routers.chat import router as chat_router
@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logger() # 配置日志组件
    settings = get_settings()
    logger.info(f"{settings.APP_NAME} 启动.. | 使用环境： {settings.APP_ENV}")
    # 应用启动时执行
    # 确保 MinIO 桶的存在
    try:
        ensure_bucket_exists()
    except Exception as e:
        logger.error(
            "startup_dependency_failed | dependency=minio error_type={}",
            type(e).__name__,
        )
    try:
        check_vector_store_health()
    except Exception as e:
        logger.error(
            "startup_dependency_failed | dependency=vector_store error_type={}",
            type(e).__name__,
        )
    try:
        await check_neo4j_health()
    except Exception as e:
        logger.error(
            "startup_dependency_failed | dependency=neo4j error_type={}",
            type(e).__name__,
        )

    yield
    # 应用关闭时执行
    # 关闭数据库连接池
    await close_neo4j_driver()
    await engine.dispose()
    logger.info(f"{settings.APP_NAME} 关闭.. ")


def create_app() -> FastAPI:
    disable_uvicorn_access_log()
    settings = get_settings()

    # 创建应用
    # 注册生命周期管理器
    app = FastAPI(title=settings.APP_NAME, 
                  version="1.0.0",
                  debug=False,
                  lifespan=lifespan,
                  )


    # 注册中间件
    app.add_middleware(LoggingMiddleware)
    # 注册跨域中间件
    app.add_middleware(CORSMiddleware,
                       allow_origins=["http://localhost:3000","http://localhost:5173"],
                       allow_credentials=True,
                       allow_methods=["*"],
                       allow_headers=["*"])



    # 注册异常处理器
    register_exception_handlers(app)

    # 注册路由
    # app.include_router(user_router, prefix="/api/v1")
    app.include_router(chat_router)

    return app

# 创建fastapi 应用
app = create_app()


@app.get("/", include_in_schema=False)
async def service_info() -> dict[str, str]:
    return {
        "name": app.title,
        "status": "ok",
        "docs": "/docs",
        "health": "/health",
        "chat": "/api/v1/chat",
    }


# 健康检查路由； 能访问通，就代表应用启动
@app.get("/health")
async def health_check():
    # prometheus 规范约束，返回的 status 必须是 ok，代表健康
    return {"status": "ok"}


@app.get("/health/deps")
async def health_deps():
    """检查核心依赖可用性（PostgreSQL / Redis / MinIO / vector store / Neo4j）。"""
    settings = get_settings()
    trace_id = get_trace_id()
    result = {
        "status": "ok",
        "trace_id": trace_id,
        "dependencies": {
            "postgres": {"ok": True, "error": ""},
            "redis": {"ok": True, "error": ""},
            "minio": {"ok": True, "error": ""},
            "vector_store": {"ok": True, "error": ""},
            "neo4j": {"ok": True, "error": ""},
        },
    }

    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        result["dependencies"]["postgres"] = {
            "ok": False,
            "code": "POSTGRES_UNAVAILABLE",
            "message": DEPENDENCY_ERROR_MESSAGE,
            "trace_id": trace_id,
        }

    try:
        redis_client = await get_redis_client()
        await redis_client.ping()
    except Exception:
        result["dependencies"]["redis"] = {
            "ok": False,
            "code": "REDIS_UNAVAILABLE",
            "message": DEPENDENCY_ERROR_MESSAGE,
            "trace_id": trace_id,
        }

    try:
        minio_client = get_minio_client()
        minio_client.bucket_exists(settings.MINIO_BUCKET)
    except Exception:
        result["dependencies"]["minio"] = {
            "ok": False,
            "code": "MINIO_UNAVAILABLE",
            "message": DEPENDENCY_ERROR_MESSAGE,
            "trace_id": trace_id,
        }

    try:
        vector_status = get_vector_store_status()
        if vector_status.get("ready") is False:
            vector_status = {
                **vector_status,
                "code": "VECTOR_STORE_NOT_READY",
                "message": "证据库尚未就绪",
                "trace_id": trace_id,
            }
        result["dependencies"]["vector_store"] = vector_status
    except Exception:
        result["dependencies"]["vector_store"] = {
            "ok": False,
            "code": "VECTOR_STORE_UNAVAILABLE",
            "message": DEPENDENCY_ERROR_MESSAGE,
            "trace_id": trace_id,
        }

    try:
        neo4j_driver = get_neo4j_driver()
        await neo4j_driver.verify_connectivity()
    except Exception:
        result["dependencies"]["neo4j"] = {
            "ok": False,
            "code": "NEO4J_UNAVAILABLE",
            "message": DEPENDENCY_ERROR_MESSAGE,
            "trace_id": trace_id,
        }

    if any(
        not item["ok"] or item.get("ready") is False
        for item in result["dependencies"].values()
    ):
        result["status"] = "degraded"

    return result
