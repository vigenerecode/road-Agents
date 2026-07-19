from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.core.error_response import (
    ApiError,
    PublicError,
    error_payload,
    request_trace_id,
    resolve_public_error,
)

# 定义常用的错误码，错误消息
ERROR_CODE_400 = 400
ERROR_MSG_400 = "请求参数错误"

ERROR_CODE_404 = 404
ERROR_MSG_404 = "资源不存在"

ERROR_CODE_500 = 500
ERROR_MSG_500 = "服务器内部错误"

ERR_PERM_NOT_FOUND = 40003
ERR_PERM_NOT_FOUND_MSG = "权限不存在"


class BizException(Exception):
    """业务异常"""
    def __init__(self, code: int = 400, message: str = "业务异常"):
        self.code = code
        self.message = message

def register_exception_handlers(app: FastAPI) -> None:

    def response(
        request: Request,
        *,
        status_code: int,
        public_error: PublicError,
    ) -> JSONResponse:
        trace_id = request_trace_id(request)
        headers = {"X-Trace-ID": trace_id}
        if request.url.path.startswith("/api/v1/demo/"):
            headers["Cache-Control"] = "no-store"
        return JSONResponse(
            status_code=status_code,
            content=error_payload(public_error, trace_id),
            headers=headers,
        )

    @app.exception_handler(ApiError)
    async def api_exception_handler(request: Request, exc: ApiError):
        public_error = resolve_public_error(
            exc.code,
            status_code=exc.status_code,
        )
        logger.error(
            "api_error | trace_id={} code={} error_type={}",
            request_trace_id(request),
            public_error.code,
            type(exc).__name__,
        )
        return response(
            request,
            status_code=exc.status_code,
            public_error=public_error,
        )

    @app.exception_handler(BizException)
    async def biz_exception_handler(request: Request, exc: BizException):
        return response(
            request,
            status_code=200,
            public_error=resolve_public_error(exc.code, status_code=200),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request,
        _exc: RequestValidationError,
    ):
        return response(
            request,
            status_code=422,
            public_error=resolve_public_error(
                "VALIDATION_ERROR",
                status_code=422,
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        return response(
            request,
            status_code=exc.status_code,
            public_error=resolve_public_error(
                exc.status_code,
                status_code=exc.status_code,
            ),
        )

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        trace_id = request_trace_id(request)
        logger.error(
            "unhandled_exception | trace_id={} error_type={}",
            trace_id,
            type(exc).__name__,
        )
        return response(
            request,
            status_code=500,
            public_error=resolve_public_error(
                "INTERNAL_ERROR",
                status_code=500,
            ),
        )
