from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from .observability import logger


class DomainError(Exception):
    pass


class NotFoundError(DomainError):
    pass


class ConflictError(DomainError):
    pass


class InvalidInputError(DomainError):
    pass


class HoldExpiredError(DomainError):
    pass


class ForbiddenError(DomainError):
    pass


class DuplicateUserError(DomainError):
    pass


class InvalidSessionError(DomainError):
    pass


class InvalidCredentialsError(DomainError):
    pass


class InvalidRoleError(DomainError):
    pass


class InvalidResetError(DomainError):
    pass


class SessionNotFoundError(DomainError):
    pass


class UntrustedOriginError(DomainError):
    pass


class UnavailableError(DomainError):
    pass


class RateLimitError(DomainError):
    def __init__(self, retry_after: int):
        super().__init__()
        self.retry_after = retry_after


ERRORS = {
    NotFoundError: (404, "Resource not found"),
    ConflictError: (409, "Request conflict"),
    InvalidInputError: (422, "Invalid input"),
    HoldExpiredError: (410, "Hold expired or no longer available"),
    ForbiddenError: (403, "Permission denied"),
    DuplicateUserError: (409, "User already exists"),
    InvalidSessionError: (401, "Invalid or expired session"),
    InvalidCredentialsError: (401, "Invalid email or password"),
    InvalidRoleError: (422, "Invalid signup role"),
    InvalidResetError: (400, "Invalid or expired reset link"),
    SessionNotFoundError: (404, "Session not found"),
    UntrustedOriginError: (403, "Untrusted origin"),
    UnavailableError: (503, "Service unavailable"),
    RateLimitError: (429, "Too many requests"),
    RequestValidationError: (422, "Validation error"),
}

SAFE_VALIDATION_MESSAGES = {
    "booking_app_contact",
    "booking_contact_required",
    "court_local_time",
    "court_hours",
    "closure_range",
    "venue_timezone",
    "timestamp",
    "hold_interval",
    "missing",
    "extra_forbidden",
    "int_type",
    "literal_error",
    "string_too_short",
    "string_too_long",
    "greater_than_equal",
    "less_than_equal",
}


def _validation_errors(exc: RequestValidationError) -> list[dict[str, str]]:
    errors = []
    for error in exc.errors():
        location = error["loc"]
        field = location[1] if len(location) > 1 else "body"
        # Never echo unknown field names, rejected inputs or custom validator text.
        if error["type"] == "extra_forbidden" or not isinstance(field, str):
            field = "body"

        if error["type"] in SAFE_VALIDATION_MESSAGES:
            message = error["msg"]
        elif field == "email":
            message = "Enter a valid email address"
        elif field == "customer_phone":
            message = "Enter 10 to 15 digits with an optional leading +"
        elif field == "contact":
            message = "Enter 10 to 15 digits, with at most 15 characters including +"
        else:
            message = "Invalid value"
        errors.append({"field": field, "message": message})
    return errors


async def handle_error(request: Request, exc: Exception) -> JSONResponse:
    status_code, detail = ERRORS.get(type(exc), (500, "Internal server error"))
    headers = {"Cache-Control": "no-store"}
    if isinstance(exc, (ConflictError, InvalidInputError)) and exc.args:
        # Only explicit, static messages from the service layer.
        detail = str(exc)
    if status_code == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if isinstance(exc, RateLimitError):
        headers["Retry-After"] = str(exc.retry_after)
    elif isinstance(exc, HTTPException):
        status_code = exc.status_code
        detail = (
            HTTPStatus(status_code).phrase
            if status_code in HTTPStatus
            else "Request failed"
        )
        headers.update(exc.headers or {})

    if status_code >= 500:
        endpoint = request.scope.get("endpoint")
        logger.error(
            "request_failed",
            module=getattr(endpoint, "__module__", "unknown"),
            function=getattr(endpoint, "__name__", "unknown"),
            error=type(exc).__name__,
            cause=type(exc.__cause__).__name__,
        )
    body = {
        "type": "about:blank",
        "title": HTTPStatus(status_code).phrase
        if status_code in HTTPStatus
        else "Request failed",
        "status": status_code,
        "detail": detail,
        "request_id": request.state.request_id,
        "success": False,
    }
    if isinstance(exc, RequestValidationError):
        body["errors"] = _validation_errors(exc)
    return JSONResponse(
        body,
        status_code=status_code,
        headers=headers,
        media_type="application/problem+json",
    )


def register_error_handlers(app: FastAPI) -> None:
    for error in (DomainError, HTTPException, RequestValidationError):
        app.add_exception_handler(error, handle_error)

    @app.middleware("http")
    async def unexpected_error(request: Request, call_next):
        try:
            return await call_next(request)
        except Exception as exc:  # noqa: BLE001 - avoid leaking exception text through server logs
            return await handle_error(request, exc)
