from __future__ import annotations

import uuid
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any

from fastapi import Request


INTERNAL_ERROR_MESSAGE = "服务器内部错误"
VALIDATION_ERROR_MESSAGE = "请求参数错误"
DEPENDENCY_ERROR_MESSAGE = "依赖服务不可用"
REQUEST_ERROR_MESSAGE = "请求失败"


@dataclass(frozen=True)
class PublicError:
    code: str
    message: str


PUBLIC_ERROR_CATALOG: dict[str, PublicError] = {
    "REQUEST_ERROR": PublicError("REQUEST_ERROR", REQUEST_ERROR_MESSAGE),
    "INTERNAL_ERROR": PublicError("INTERNAL_ERROR", INTERNAL_ERROR_MESSAGE),
    "CHAT_INTERNAL_ERROR": PublicError(
        "CHAT_INTERNAL_ERROR",
        INTERNAL_ERROR_MESSAGE,
    ),
    "CHAT_STREAM_ERROR": PublicError(
        "CHAT_STREAM_ERROR",
        INTERNAL_ERROR_MESSAGE,
    ),
    "VALIDATION_ERROR": PublicError(
        "VALIDATION_ERROR",
        VALIDATION_ERROR_MESSAGE,
    ),
    "BAD_REQUEST": PublicError("BAD_REQUEST", "请求参数错误"),
    "UNAUTHORIZED": PublicError("UNAUTHORIZED", "未授权"),
    "FORBIDDEN": PublicError("FORBIDDEN", "禁止访问"),
    "NOT_FOUND": PublicError("NOT_FOUND", "资源不存在"),
    "METHOD_NOT_ALLOWED": PublicError(
        "METHOD_NOT_ALLOWED",
        "请求方法不支持",
    ),
    "POSTGRES_UNAVAILABLE": PublicError(
        "POSTGRES_UNAVAILABLE",
        DEPENDENCY_ERROR_MESSAGE,
    ),
    "REDIS_UNAVAILABLE": PublicError(
        "REDIS_UNAVAILABLE",
        DEPENDENCY_ERROR_MESSAGE,
    ),
    "MINIO_UNAVAILABLE": PublicError(
        "MINIO_UNAVAILABLE",
        DEPENDENCY_ERROR_MESSAGE,
    ),
    "VECTOR_STORE_UNAVAILABLE": PublicError(
        "VECTOR_STORE_UNAVAILABLE",
        DEPENDENCY_ERROR_MESSAGE,
    ),
    "VECTOR_STORE_NOT_READY": PublicError(
        "VECTOR_STORE_NOT_READY",
        "证据库尚未就绪",
    ),
    "NEO4J_UNAVAILABLE": PublicError(
        "NEO4J_UNAVAILABLE",
        DEPENDENCY_ERROR_MESSAGE,
    ),
    "DEMO_INVALID_CURSOR": PublicError(
        "DEMO_INVALID_CURSOR",
        "分页游标格式无效",
    ),
    "DEMO_INVALID_TRACE_ID": PublicError(
        "DEMO_INVALID_TRACE_ID",
        "Trace 编号格式无效",
    ),
    "DEMO_TRACE_NOT_FOUND": PublicError(
        "DEMO_TRACE_NOT_FOUND",
        "Trace 记录不存在",
    ),
    "DEMO_TRACE_MALFORMED": PublicError(
        "DEMO_TRACE_MALFORMED",
        "Trace 记录格式无效",
    ),
    "DEMO_ARTIFACT_TOO_LARGE": PublicError(
        "DEMO_ARTIFACT_TOO_LARGE",
        "演示记录文件超过大小限制",
    ),
    "DEMO_ARTIFACT_UNAVAILABLE": PublicError(
        "DEMO_ARTIFACT_UNAVAILABLE",
        "演示记录暂不可用",
    ),
    "DEMO_INVALID_BENCHMARK_ID": PublicError(
        "DEMO_INVALID_BENCHMARK_ID",
        "Benchmark 编号格式无效",
    ),
    "DEMO_BENCHMARK_NOT_FOUND": PublicError(
        "DEMO_BENCHMARK_NOT_FOUND",
        "Benchmark 记录不存在",
    ),
    "DEMO_BENCHMARK_MALFORMED": PublicError(
        "DEMO_BENCHMARK_MALFORMED",
        "Benchmark 记录格式无效",
    ),
}

_LEGACY_STATUS_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    500: "INTERNAL_ERROR",
}

_trace_id_var: ContextVar[str | None] = ContextVar(
    "request_trace_id",
    default=None,
)


def new_trace_id() -> str:
    return f"api-{uuid.uuid4().hex[:12]}"


def bind_trace_id(trace_id: str) -> Token:
    return _trace_id_var.set(trace_id)


def reset_trace_id(token: Token) -> None:
    _trace_id_var.reset(token)


def get_trace_id() -> str:
    return _trace_id_var.get() or new_trace_id()


def request_trace_id(request: Request) -> str:
    trace_id = getattr(request.state, "trace_id", None)
    return str(trace_id) if trace_id else get_trace_id()


def resolve_public_error(code: object, *, status_code: int) -> PublicError:
    """Map untrusted exception metadata to a stable public error."""
    catalog_code = _LEGACY_STATUS_CODES.get(code) if type(code) is int else code
    public_error = (
        PUBLIC_ERROR_CATALOG.get(catalog_code)
        if isinstance(catalog_code, str)
        else None
    )
    if public_error is not None:
        return public_error
    fallback_code = "INTERNAL_ERROR" if status_code >= 500 else "REQUEST_ERROR"
    return PUBLIC_ERROR_CATALOG[fallback_code]


def error_payload(public_error: PublicError, trace_id: str) -> dict[str, Any]:
    return {
        "code": public_error.code,
        "message": public_error.message,
        "trace_id": trace_id,
    }


@dataclass
class ApiError(Exception):
    status_code: int
    code: str
    message: str
