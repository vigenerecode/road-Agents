from __future__ import annotations

from datetime import UTC, datetime
from fastapi import APIRouter, Query, Response

from src.api.schemas.demo import (
    CapabilityItem,
    BenchmarkDetailResponse,
    BenchmarkListResponse,
    DemoCapabilitiesResponse,
    DemoDependencyStatus,
    DemoStatusResponse,
    TraceDetailResponse,
    TraceListResponse,
)
from src.core.config import get_settings
from src.core.error_response import ApiError
from src.core.error_response import get_trace_id
from src.services.demo_artifacts import (
    DemoArtifactError,
    benchmark_artifact_readiness,
    list_benchmark_artifacts,
    list_trace_artifacts,
    load_benchmark_artifact,
    load_trace_artifact,
    trace_artifact_readiness,
)
from src.services.dependency_health import collect_dependency_health


router = APIRouter(prefix="/api/v1/demo", tags=["demo"])


def _prepare_response(response: Response) -> tuple[datetime, str]:
    response.headers["Cache-Control"] = "no-store"
    return datetime.now(UTC), get_trace_id()


_CAPABILITIES = (
    ("chat_stream", "available", "流式问诊", "患者端真实 POST SSE 聊天能力"),
    ("health", "available", "API 健康", "基础 API 存活检查"),
    ("dependency_health", "available", "依赖健康", "核心依赖实时可用性检查"),
    ("agent_traces", "available", "Agent Trace", "脱敏执行元数据只读展示"),
    ("benchmarks", "available", "Benchmark", "离线评测报告只读展示"),
    (
        "evidence_critic",
        "available",
        "证据审查",
        "Agent 工作流内置的规则型证据审查能力",
    ),
    (
        "trace_correlation",
        "not_exposed",
        "Trace 关联",
        "API 请求编号与 Agent Trace 尚未建立关联契约",
    ),
    ("structured_risk", "not_exposed", "结构化风险", "当前后端未公开结构化风险事件"),
    ("knowledge_sources", "not_exposed", "知识来源", "当前后端未公开结构化来源"),
    ("consultation_history", "not_exposed", "问诊历史", "当前后端未公开历史接口"),
    ("patient_profiles", "not_exposed", "患者档案", "当前后端未公开档案接口"),
    ("authentication", "not_exposed", "真实认证", "当前聊天身份不构成认证契约"),
    ("safe_live_demo", "not_exposed", "安全演示会话", "尚无服务端隔离的匿名演示契约"),
)


@router.get("/capabilities", response_model=DemoCapabilitiesResponse)
async def demo_capabilities(response: Response) -> DemoCapabilitiesResponse:
    generated_at, trace_id = _prepare_response(response)
    settings = get_settings()
    dynamic_status = {
        "agent_traces": trace_artifact_readiness(settings.DEMO_TRACE_DIR),
        "benchmarks": benchmark_artifact_readiness(settings.DEMO_BENCHMARK_DIR),
    }
    return DemoCapabilitiesResponse(
        generated_at=generated_at,
        trace_id=trace_id,
        capabilities=[
            CapabilityItem(
                key=key,
                status=dynamic_status.get(key, status),
                label=label,
                description=description,
            )
            for key, status, label, description in _CAPABILITIES
        ],
    )


@router.get("/status", response_model=DemoStatusResponse)
async def demo_status(response: Response) -> DemoStatusResponse:
    generated_at, trace_id = _prepare_response(response)
    health = await collect_dependency_health()
    dependencies = [
        _map_dependency(name, health["dependencies"].get(name, {"ok": False}))
        for name in ("postgres", "redis", "minio", "vector_store", "neo4j")
    ]
    return DemoStatusResponse(
        generated_at=generated_at,
        trace_id=trace_id,
        status=(
            "ready"
            if all(item.status == "ready" for item in dependencies)
            else "degraded"
        ),
        dependencies=dependencies,
    )


def _map_dependency(name: str, raw: dict[str, object]) -> DemoDependencyStatus:
    ok = raw.get("ok") is True
    ready = raw.get("ready") if isinstance(raw.get("ready"), bool) else None
    if not ok:
        status = "unavailable"
        expected_code = {
            "postgres": "POSTGRES_UNAVAILABLE",
            "redis": "REDIS_UNAVAILABLE",
            "minio": "MINIO_UNAVAILABLE",
            "vector_store": "VECTOR_STORE_UNAVAILABLE",
            "neo4j": "NEO4J_UNAVAILABLE",
        }[name]
        code = expected_code
    elif ready is False:
        status = "not_ready"
        code = "VECTOR_STORE_NOT_READY" if name == "vector_store" else None
    else:
        status = "ready"
        code = None
    return DemoDependencyStatus(
        name=name,
        status=status,
        ok=ok,
        ready=ready,
        code=code,
    )


@router.get("/traces", response_model=TraceListResponse)
async def demo_traces(
    response: Response,
    limit: int = Query(default=20, ge=1, le=500),
    cursor: str | None = Query(default=None, max_length=512),
) -> TraceListResponse:
    settings = get_settings()
    if limit > settings.DEMO_MAX_LIST_ITEMS:
        raise ApiError(status_code=400, code="BAD_REQUEST", message="请求参数错误")
    generated_at, trace_id = _prepare_response(response)
    try:
        items, next_cursor = list_trace_artifacts(
            settings.DEMO_TRACE_DIR,
            limit=limit,
            cursor=cursor,
        )
    except DemoArtifactError as exc:
        raise _artifact_api_error(exc) from None
    return TraceListResponse(
        generated_at=generated_at,
        trace_id=trace_id,
        items=items,
        next_cursor=next_cursor,
        limit=limit,
    )


@router.get("/traces/{trace_id}", response_model=TraceDetailResponse)
async def demo_trace_detail(
    trace_id: str,
    response: Response,
) -> TraceDetailResponse:
    generated_at, request_id = _prepare_response(response)
    try:
        trace = load_trace_artifact(get_settings().DEMO_TRACE_DIR, trace_id)
    except DemoArtifactError as exc:
        raise _artifact_api_error(exc) from None
    return TraceDetailResponse(
        generated_at=generated_at,
        trace_id=request_id,
        trace=trace,
    )


def _artifact_api_error(error: DemoArtifactError) -> ApiError:
    mapping = {
        "INVALID_CURSOR": (400, "DEMO_INVALID_CURSOR"),
        "INVALID_ARTIFACT_ID": (400, "DEMO_INVALID_TRACE_ID"),
        "ARTIFACT_NOT_FOUND": (404, "DEMO_TRACE_NOT_FOUND"),
        "ARTIFACT_MALFORMED": (422, "DEMO_TRACE_MALFORMED"),
        "ARTIFACT_TOO_LARGE": (413, "DEMO_ARTIFACT_TOO_LARGE"),
        "ARTIFACT_UNAVAILABLE": (503, "DEMO_ARTIFACT_UNAVAILABLE"),
        "INVALID_ARTIFACT_PATH": (503, "DEMO_ARTIFACT_UNAVAILABLE"),
    }
    status_code, code = mapping.get(
        error.code,
        (503, "DEMO_ARTIFACT_UNAVAILABLE"),
    )
    return ApiError(status_code=status_code, code=code, message=error.message)


@router.get("/benchmarks", response_model=BenchmarkListResponse)
async def demo_benchmarks(
    response: Response,
    limit: int = Query(default=20, ge=1, le=500),
    cursor: str | None = Query(default=None, max_length=512),
) -> BenchmarkListResponse:
    settings = get_settings()
    if limit > settings.DEMO_MAX_LIST_ITEMS:
        raise ApiError(status_code=400, code="BAD_REQUEST", message="请求参数错误")
    generated_at, trace_id = _prepare_response(response)
    try:
        items, next_cursor = list_benchmark_artifacts(
            settings.DEMO_BENCHMARK_DIR,
            limit=limit,
            cursor=cursor,
        )
    except DemoArtifactError as exc:
        raise _benchmark_api_error(exc) from None
    return BenchmarkListResponse(
        generated_at=generated_at,
        trace_id=trace_id,
        items=items,
        next_cursor=next_cursor,
        limit=limit,
    )


@router.get("/benchmarks/{run_id}", response_model=BenchmarkDetailResponse)
async def demo_benchmark_detail(
    run_id: str,
    response: Response,
) -> BenchmarkDetailResponse:
    generated_at, trace_id = _prepare_response(response)
    try:
        benchmark = load_benchmark_artifact(
            get_settings().DEMO_BENCHMARK_DIR,
            run_id,
        )
    except DemoArtifactError as exc:
        raise _benchmark_api_error(exc) from None
    return BenchmarkDetailResponse(
        generated_at=generated_at,
        trace_id=trace_id,
        benchmark=benchmark,
    )


def _benchmark_api_error(error: DemoArtifactError) -> ApiError:
    mapping = {
        "INVALID_CURSOR": (400, "DEMO_INVALID_CURSOR"),
        "INVALID_ARTIFACT_ID": (400, "DEMO_INVALID_BENCHMARK_ID"),
        "ARTIFACT_NOT_FOUND": (404, "DEMO_BENCHMARK_NOT_FOUND"),
        "ARTIFACT_MALFORMED": (422, "DEMO_BENCHMARK_MALFORMED"),
        "ARTIFACT_TOO_LARGE": (413, "DEMO_ARTIFACT_TOO_LARGE"),
        "ARTIFACT_UNAVAILABLE": (503, "DEMO_ARTIFACT_UNAVAILABLE"),
        "INVALID_ARTIFACT_PATH": (503, "DEMO_ARTIFACT_UNAVAILABLE"),
    }
    status_code, code = mapping.get(
        error.code,
        (503, "DEMO_ARTIFACT_UNAVAILABLE"),
    )
    return ApiError(status_code=status_code, code=code, message=error.message)
