# 读取环境变量
from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource


_REMOVED_DOTENV_KEYS = {
    "MILVUS_HOST",
    "MILVUS_PORT",
    "VECTOR_BACKEND",
}

class Settings(BaseSettings):
    APP_NAME: str = "tiangong-agent"
    APP_ENV: str = "dev"
    APP_DEBUG: bool = False
    APP_RUNTIME_MODE: Literal["minimal", "standard"] = "minimal"
    MINIO_ENABLED: bool = False
    NEO4J_ENABLED: bool = False
    DEPENDENCY_CHECK_TIMEOUT_SECONDS: float = Field(
        default=2.0,
        gt=0.0,
        le=10.0,
    )

    # Read-only engineering demo API (disabled unless explicitly enabled)
    ENABLE_DEMO_API: bool = False
    DEMO_TRACE_DIR: str = "data/traces"
    DEMO_BENCHMARK_DIR: str = "data/benchmarks"
    DEMO_MAX_LIST_ITEMS: int = Field(default=100, ge=1, le=500)

    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_USER: str = "medical"
    DB_PASSWORD: str = "medical123"
    DB_NAME: str = "medical_db"

    # Redis
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str = ""
    REDIS_DB: int = 0

    # MinIO
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET: str = "knowledge-docs"
    MINIO_SECURE: bool = False

    # Vector store
    VECTOR_STORE_PATH: str = "data/chroma"
    VECTOR_EMBEDDING_DIM: int = 1024
    MEMORY_RECALL_LIMIT: int = Field(default=5, ge=1, le=20)
    MEMORY_RECALL_MIN_SCORE: float = Field(default=0.60, ge=0.0, le=1.0)
    MEMORY_DECAY_HALF_LIFE_DAYS: float = Field(default=180.0, gt=0.0, le=3650.0)

    # Knowledge Agent execution mode
    KNOWLEDGE_AGENT_MODE: Literal["react", "framework"] = "react"
    KNOWLEDGE_REACT_MAX_STEPS: int = Field(default=4, ge=1, le=10)

    # Independent Evidence Critic (P4-C is shadow/off only)
    CRITIC_MODE: Literal["off", "shadow", "enforce_high_risk"] = "shadow"
    CRITIC_TIMEOUT_SECONDS: float = Field(default=8.0, gt=0.0, le=10.0)
    CRITIC_MIN_CONFIDENCE: float = Field(default=0.75, ge=0.0, le=1.0)
    CRITIC_RUBRIC_VERSION: Literal["medical_critic_v1"] = "medical_critic_v1"

    # Neo4j
    NEO4J_URI: str = "bolt://localhost:7687"
    NEO4J_USER: str = "neo4j"
    NEO4J_PASSWORD: str = "medical123"

    # 模型
    DASHSCOPE_API_KEY: str = ""
       # 聊天模型
    BASE_URL_CHAT: str = ""
    DEEPSEEK_API_KEY: str = ""
    CHAT_MODEL: str = "deepseek-chat"
    EMBEDDING_MODEL: str = "text-embedding-v3"
    VL_MODEL: str = "qwen-vl"

    LOG_LEVEL: str = "DEBUG"
    LOG_DIR: str = "logs"

    MINERU_API_URL: str = ""
    MINERU_BACKEND: str = ""
    MINERU_TIMEOUT: int = 60

    @model_validator(mode="after")
    def _reject_uncalibrated_critic_enforcement(self) -> "Settings":
        if self.CRITIC_MODE == "enforce_high_risk":
            raise ValueError(
                "CRITIC_MODE=enforce_high_risk requires P4-D calibration approval"
            )
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[object, ...]:
        del settings_cls

        def filtered_dotenv_settings() -> dict[str, Any]:
            values = dotenv_settings()
            return {
                key: value
                for key, value in values.items()
                if key.upper() not in _REMOVED_DOTENV_KEYS
            }

        return (
            init_settings,
            env_settings,
            filtered_dotenv_settings,
            file_secret_settings,
        )


    @property
    def DATABASE_URL(self) -> str:
        return (
            f"postgresql+asyncpg://{self.DB_USER}:{self.DB_PASSWORD}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
        )

    # 指定环境变量文件
    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "forbid",
    }

# 保存到内存缓存中。以后直接获取。
@lru_cache  # lru 把对象实例保存到内存中。这是一种单例的实现
def get_settings() -> Settings:
    return Settings()

def get_llm(temperature: float = 0.7):
    """Return the configured chat model identifier used by LangChain agents.

    `temperature` is accepted for worker-agent compatibility. The current
    create_agent usage passes a model identifier string, so temperature is not
    applied until this helper returns a concrete chat model instance.
    """
    _ = temperature
    return get_settings().CHAT_MODEL
