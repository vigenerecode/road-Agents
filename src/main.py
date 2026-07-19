from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from src.core.config import get_settings
from src.middlewares.logging import LoggingMiddleware
from src.core.exceptions import register_exception_handlers
from src.core.logger import disable_uvicorn_access_log, setup_logger
from src.services.dependency_health import collect_dependency_health
from loguru import logger



# 使用上下文管理器感知项目的生命周期
from contextlib import asynccontextmanager
from src.api.routers.chat import router as chat_router
from src.api.routers.demo import router as demo_router


engine = None


async def get_redis_client():
    from src.infra.redis_cache import get_redis_client as factory

    return await factory()


def get_minio_client():
    from src.infra.minio_client import get_minio_client as factory

    return factory()


def get_vector_store_status():
    from src.infra.vector_store import get_vector_store_status as factory

    return factory()


def get_neo4j_driver():
    from src.infra.neo4j_client import get_neo4j_driver as factory

    return factory()


async def close_neo4j_driver() -> None:
    from src.infra.neo4j_client import close_neo4j_driver as close

    await close()


def _get_database_engine():
    if engine is not None:
        return engine
    from src.infra.database import engine as database_engine

    return database_engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logger() # 配置日志组件
    settings = get_settings()
    logger.info(f"{settings.APP_NAME} 启动.. | 使用环境： {settings.APP_ENV}")
    dependency_status = await collect_dependency_health(
        settings=settings,
        db_engine=engine,
        redis_factory=get_redis_client,
        minio_factory=get_minio_client,
        vector_status_factory=get_vector_store_status,
        neo4j_factory=get_neo4j_driver,
    )
    if dependency_status["status"] != "ok":
        logger.warning(
            "startup_dependencies_degraded | mode={}",
            settings.APP_RUNTIME_MODE,
        )

    try:
        yield
    finally:
        if settings.NEO4J_ENABLED:
            try:
                await close_neo4j_driver()
            except Exception as exc:
                logger.error(
                    "shutdown_dependency_failed | dependency=neo4j "
                    "error_type={}",
                    type(exc).__name__,
                )
        if settings.APP_RUNTIME_MODE == "standard":
            try:
                await _get_database_engine().dispose()
            except Exception as exc:
                logger.error(
                    "shutdown_dependency_failed | dependency=postgres "
                    "error_type={}",
                    type(exc).__name__,
                )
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
    if settings.ENABLE_DEMO_API:
        app.include_router(demo_router)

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
    return await collect_dependency_health(
        settings=get_settings(),
        db_engine=engine,
        redis_factory=get_redis_client,
        minio_factory=get_minio_client,
        vector_status_factory=get_vector_store_status,
        neo4j_factory=get_neo4j_driver,
    )
