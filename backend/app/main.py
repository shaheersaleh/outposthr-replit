import logging
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .errors import register_exception_handlers
from .outposthr import router as outposthr_router
from .routers import health


settings = get_settings()
log_level = (
    logging.CRITICAL + 10
    if settings.log_level == "silent"
    else settings.log_level.upper()
)
logging.basicConfig(
    level=log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.integration_mode = settings.outposthr_integration_mode
    yield


app = FastAPI(
    title="OutpostHR API",
    version="0.1.0",
    description="BambooHR-native candidate scoring and hiring workflow intelligence API.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or str(uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["x-request-id"] = request_id
    return response


register_exception_handlers(app)
api_prefix = "/api/v1"
app.include_router(health.router, prefix=api_prefix)
app.include_router(outposthr_router, prefix=api_prefix)
