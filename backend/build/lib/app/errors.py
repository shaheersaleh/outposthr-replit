import logging
from typing import Any

import psycopg
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


logger = logging.getLogger("outpost.errors")


class AppError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: Any | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def not_found(resource: str) -> AppError:
    return AppError(404, "not_found", f"{resource} was not found.")


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: Any | None = None,
) -> JSONResponse:
    error = {
        "code": code,
        "message": message,
        "requestId": getattr(request.state, "request_id", None),
    }
    if details is not None:
        error["details"] = jsonable_encoder(details)
    return JSONResponse(status_code=status_code, content={"error": error})


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, error: AppError) -> JSONResponse:
        return error_response(request, error.status_code, error.code, error.message, error.details)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        return error_response(
            request,
            400,
            "validation_error",
            "The request data is invalid.",
            error.errors(),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
        if isinstance(error.detail, dict):
            message = error.detail.get("message")
            code = error.detail.get("code")
            if isinstance(message, str) and isinstance(code, str):
                return error_response(request, error.status_code, code, message)
        if error.status_code == 404 and error.detail == "Not Found":
            return error_response(
                request,
                404,
                "route_not_found",
                f"No route matches {request.method} {request.url.path}.",
            )
        return error_response(request, error.status_code, "http_error", str(error.detail))

    @app.exception_handler(psycopg.Error)
    async def handle_database_error(request: Request, error: psycopg.Error) -> JSONResponse:
        if isinstance(error, psycopg.errors.UniqueViolation):
            return error_response(
                request, 409, "conflict", "A record with these unique values already exists.",
                {"constraint": error.diag.constraint_name},
            )
        if isinstance(error, psycopg.errors.ForeignKeyViolation):
            return error_response(
                request, 409, "relationship_conflict",
                "The referenced record does not exist or is still in use.",
                {"constraint": error.diag.constraint_name},
            )
        if isinstance(error, psycopg.errors.InvalidTextRepresentation):
            return error_response(
                request, 400, "invalid_identifier", "One of the supplied identifiers is invalid.",
            )
        if error.sqlstate == "P0001" and error.diag.message_detail == "outpost_invalid_application_transition":
            return error_response(
                request, 409, "invalid_application_transition",
                error.diag.message_primary or "The application transition is invalid.",
            )
        logger.error("Unhandled PostgreSQL error", exc_info=(type(error), error, error.__traceback__))
        return error_response(request, 500, "database_error", "An unexpected database error occurred.")

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        logger.error("Unhandled request error", exc_info=(type(error), error, error.__traceback__))
        return error_response(request, 500, "internal_error", "An unexpected error occurred.")
