import logging
import time

from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.config import settings

logger = logging.getLogger(__name__)


class AuthMiddleware(BaseHTTPMiddleware):
    """API Key authentication middleware."""

    async def dispatch(self, request: Request, call_next):
        # Skip auth for docs, openapi, and health
        skip_paths = {"/docs", "/openapi.json", "/redoc", "/health", "/favicon.ico", "/metrics"}
        if request.url.path in skip_paths:
            return await call_next(request)

        # Skip auth for media files
        if request.url.path.startswith("/media/"):
            return await call_next(request)

        # Check API Key
        api_key = settings.gateway.api_key
        if api_key:
            auth_header = request.headers.get("Authorization", "")
            request_key = ""
            if auth_header.startswith("Bearer "):
                request_key = auth_header[7:]
            elif auth_header.startswith("ApiKey "):
                request_key = auth_header[7:]

            # Also check X-API-Key header
            if not request_key:
                request_key = request.headers.get("X-API-Key", "")

            # Also check query parameter
            if not request_key:
                request_key = request.query_params.get("api_key", "")

            if request_key != api_key:
                return JSONResponse(
                    status_code=401,
                    content={"error": "Invalid or missing API key", "code": "unauthorized"},
                )

        return await call_next(request)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Log all requests with timing information."""

    async def dispatch(self, request: Request, call_next):
        start_time = time.time()
        response = await call_next(request)
        duration_ms = int((time.time() - start_time) * 1000)

        logger.info(
            f"{request.method} {request.url.path} -> {response.status_code} ({duration_ms}ms)"
        )
        return response


def setup_middleware(app: FastAPI):
    """Register all middleware."""
    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(AuthMiddleware)
