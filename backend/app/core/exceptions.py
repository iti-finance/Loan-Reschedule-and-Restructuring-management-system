"""Centralised exception types and handlers -> consistent JSON error envelope."""
import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.engine.types import EngineError

log = logging.getLogger("lrrms.errors")


class AppError(Exception):
    def __init__(self, message: str, code: str = "APP_ERROR", status_code: int = 400, details=None):
        self.message, self.code, self.status_code, self.details = message, code, status_code, details


class NotFound(AppError):
    def __init__(self, what: str):
        super().__init__(f"{what} not found", "NOT_FOUND", status.HTTP_404_NOT_FOUND)


class Forbidden(AppError):
    def __init__(self, message: str = "You are not permitted to perform this action"):
        super().__init__(message, "FORBIDDEN", status.HTTP_403_FORBIDDEN)


class Conflict(AppError):
    def __init__(self, message: str):
        super().__init__(message, "CONFLICT", status.HTTP_409_CONFLICT)


def _body(code: str, message: str, details=None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError):
        return JSONResponse(status_code=exc.status_code, content=_body(exc.code, exc.message, exc.details))

    @app.exception_handler(EngineError)
    async def engine_error(_: Request, exc: EngineError):
        details = {"field": exc.field, "scheme": exc.scheme,
                   "minimum": str(exc.minimum) if exc.minimum is not None else None}
        return JSONResponse(status_code=422, content=_body(exc.code, exc.message, details))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        details = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
        return JSONResponse(status_code=422, content=_body("VALIDATION_ERROR", "Invalid input", details))

    @app.exception_handler(IntegrityError)
    async def integrity_error(_: Request, exc: IntegrityError):
        log.warning("Integrity error: %s", exc.orig)
        return JSONResponse(status_code=409, content=_body("INTEGRITY_ERROR", "Record conflicts with existing data"))

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log.exception("Unhandled error")
        return JSONResponse(status_code=500, content=_body("INTERNAL_ERROR", "An unexpected error occurred"))
