import time
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from loguru import logger

from src.core.error_response import (
    bind_trace_id,
    new_trace_id,
    reset_trace_id,
)


# 日志中间件； 用于记录请求的处理时间。
class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        trace_id = new_trace_id()
        request.state.trace_id = trace_id
        token = bind_trace_id(trace_id)
        start = time.perf_counter()
        logger.info(
            "http_request_started | trace_id={} method={}",
            trace_id,
            request.method,
        )
        try:
            response = await call_next(request)
            response.headers["X-Trace-ID"] = trace_id
            elapsed = (time.perf_counter() - start) * 1000
            route = request.scope.get("route")
            route_template = getattr(route, "path", "<unmatched>")
            logger.info(
                "http_request_finished | trace_id={} method={} route={} "
                "status={} duration_ms={:.2f}",
                trace_id,
                request.method,
                route_template,
                response.status_code,
                elapsed,
            )
            return response
        except Exception as exc:
            logger.error(
                "http_request_failed | trace_id={} method={} error_type={}",
                trace_id,
                request.method,
                type(exc).__name__,
            )
            raise
        finally:
            reset_trace_id(token)
