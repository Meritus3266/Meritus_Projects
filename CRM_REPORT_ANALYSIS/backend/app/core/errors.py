import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.supabase import AuthAdminError, PostgrestError, UpstreamUnavailable

log = logging.getLogger("app.errors")

# Messages raised by our own database functions, mapped to clear API answers.
_BUSINESS_ERRORS: dict[str, tuple[int, str]] = {
    "ACCOUNT_NOT_ACTIVE": (403, "Account is not active"),
    "CATEGORY_NOT_AVAILABLE": (422, "The selected category is not available"),
    "INVALID_PHONE": (422, "Phone number must contain exactly 11 digits"),
    "INVALID_DESCRIPTION": (422, "Description must not be blank"),
    "DESCRIPTION_TOO_LONG": (422, "Description is too long"),
    "INVALID_IDEMPOTENCY_KEY": (422, "Idempotency-Key must be 8 to 128 characters"),
    "IDEMPOTENCY_KEY_REUSED": (
        409,
        "This Idempotency-Key was already used with different report content",
    ),
    # reanalysis
    "REPORT_NOT_FOUND": (404, "Report not found"),
    "REPORT_NOT_ELIGIBLE": (409, "Only Customer Feedback reports are analysed, so only they can be reanalysed"),
    # user management
    "ACTOR_NOT_SUPERVISOR": (403, "Supervisor access required"),
    "EMAIL_ALREADY_USED": (409, "A user with this email already exists"),
    "USER_NOT_FOUND": (404, "User not found"),
    "SELF_CHANGE_NOT_ALLOWED": (409, "You cannot change your own role or status, or reset your own password here"),
    "LAST_SUPERVISOR": (409, "At least one active supervisor must remain"),
    "NOTHING_TO_UPDATE": (422, "Provide a role or a status to change"),
    "INVALID_ROLE": (422, "The role must be agent or supervisor"),
    "INVALID_STATUS": (422, "The status must be active or disabled"),
    "INVALID_NAME": (422, "The name must be 1 to 100 characters"),
    "INVALID_EMAIL": (422, "Enter a valid email address"),
}

# Codes returned by Supabase Auth, mapped to clear answers.
_AUTH_ERRORS: dict[str, tuple[int, str]] = {
    "email_exists": (409, "A user with this email already exists"),
    "user_already_exists": (409, "A user with this email already exists"),
    "user_not_found": (404, "User not found"),
    "weak_password": (422, "That password is too weak. Choose a longer, less common one"),
    "same_password": (422, "The new password must be different from the current one"),
    "validation_failed": (422, "The request was not accepted by the sign in service"),
}


def _json(status: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail})


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(UpstreamUnavailable)
    async def _upstream(_: Request, __: UpstreamUnavailable):
        return _json(503, "Service temporarily unavailable. Please try again.")

    @app.exception_handler(AuthAdminError)
    async def _auth_admin(_: Request, exc: AuthAdminError):
        if exc.code in _AUTH_ERRORS:
            status, detail = _AUTH_ERRORS[exc.code]
            return _json(status, detail)
        if exc.status == 401:
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid or expired token"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        log.error("Unmapped auth error: status=%s code=%s", exc.status, exc.code)
        return _json(500, "Internal server error")

    @app.exception_handler(PostgrestError)
    async def _postgrest(_: Request, exc: PostgrestError):
        if exc.message in _BUSINESS_ERRORS:
            status, detail = _BUSINESS_ERRORS[exc.message]
            return _json(status, detail)
        if exc.status == 401:
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid or expired token"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        if exc.code == "42501":
            return _json(403, "You do not have permission to do that")
        if exc.code == "22023":
            # Validation messages written by our own database functions.
            return _json(422, exc.message)
        log.error("Unmapped database error: status=%s code=%s", exc.status, exc.code)
        return _json(500, "Internal server error")
