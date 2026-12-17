from typing import Annotated, Literal, TypedDict

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Cookie,
    Depends,
    Path,
    Request,
    Response,
    status,
)

from ..core import settings
from ..core.errors import InvalidSessionError, UnavailableError
from ..dependencies.auth import (
    CurrentSession,
    CurrentUser,
    rate_limit_auth,
    require_trusted_origin,
)
from ..dependencies.db import DBSession
from ..model import UserRole
from ..schema import (
    AccessTokenResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RefreshSessionResponse,
    RegisterRequest,
    ResetPasswordRequest,
    UserResponse,
)
from ..service import auth, password

profile_router = APIRouter(tags=["Authentication"])
router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
    dependencies=[Depends(rate_limit_auth)],
)
RefreshCookie = Annotated[str | None, Cookie(alias="refresh_token")]


class CookieOptions(TypedDict):
    key: str
    path: str
    httponly: bool
    secure: bool
    samesite: Literal["strict"]


COOKIE_OPTIONS: CookieOptions = {
    "key": "refresh_token",
    "path": router.prefix,
    "httponly": True,
    "secure": settings.COOKIE_SECURE,
    "samesite": "strict",
}


@profile_router.get("/me")
async def me(user: CurrentUser) -> UserResponse:
    return UserResponse.model_validate(user)


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(db: DBSession, data: RegisterRequest) -> MessageResponse:
    await auth.register_service(db, data, role=data.role)
    return MessageResponse(message="Registration request received")


@router.post("/register_user", status_code=status.HTTP_202_ACCEPTED)
async def register_user(db: DBSession, data: RegisterRequest) -> MessageResponse:
    await auth.register_service(db, data, role=UserRole.USER)
    return MessageResponse(message="Registration request received")


@router.post("/register_owner", status_code=status.HTTP_202_ACCEPTED)
async def register_owner(db: DBSession, data: RegisterRequest) -> MessageResponse:
    await auth.register_service(db, data, role=UserRole.OWNER)
    return MessageResponse(message="Registration request received")


def _request_meta(request: Request) -> tuple[str | None, str | None]:
    ip = request.client.host[:45] if request.client else None
    user_agent = request.headers.get("user-agent", "")[:512] or None
    return ip, user_agent


def _token_response(
    response: Response, tokens: auth.LoginTokens
) -> AccessTokenResponse:
    response.set_cookie(
        value=tokens.refresh_token,
        expires=tokens.refresh_expires_at,
        **COOKIE_OPTIONS,
    )
    return tokens.response


@router.post("/login", dependencies=[Depends(require_trusted_origin)])
async def login(
    db: DBSession,
    data: LoginRequest,
    request: Request,
    response: Response,
) -> AccessTokenResponse:
    user = await auth.authenticate_user(db, data.email, data.password)
    tokens = await auth.create_login_token(db, user, *_request_meta(request))
    return _token_response(response, tokens)


@router.post("/refresh", dependencies=[Depends(require_trusted_origin)])
async def refresh(
    db: DBSession,
    request: Request,
    response: Response,
    refresh_token: RefreshCookie = None,
) -> AccessTokenResponse:
    if not refresh_token:
        raise InvalidSessionError()
    tokens = await auth.rotate_access_token(db, refresh_token, *_request_meta(request))
    return _token_response(response, tokens)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_trusted_origin)],
)
async def logout(
    db: DBSession, response: Response, refresh_token: RefreshCookie = None
) -> None:
    await auth.logout_session(db, refresh_token)
    response.delete_cookie(**COOKIE_OPTIONS)


@router.post("/logout_all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(
    db: DBSession,
    session: CurrentSession,
    response: Response,
    refresh_token: RefreshCookie = None,
) -> None:
    await auth.logout_sessions(db, session.user_id)
    if auth.refresh_cookie_matches(refresh_token, session.user_id):
        response.delete_cookie(**COOKIE_OPTIONS)


@router.post("/logout_others", status_code=status.HTTP_204_NO_CONTENT)
async def logout_others(db: DBSession, session: CurrentSession) -> None:
    await auth.logout_sessions(db, session.user_id, keep_session=session.sid)


@router.get("/sessions")
async def sessions(
    db: DBSession, session: CurrentSession
) -> list[RefreshSessionResponse]:
    return await auth.list_sessions(db, session.user_id, session.sid)


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    db: DBSession,
    session: CurrentSession,
    response: Response,
    session_id: Annotated[
        str, Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    ],
    refresh_token: RefreshCookie = None,
) -> None:
    await auth.revoke_session(db, session.user_id, session_id)
    if auth.refresh_cookie_matches(refresh_token, session.user_id, session_id):
        response.delete_cookie(**COOKIE_OPTIONS)


@router.post("/change_password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    db: DBSession,
    session: CurrentSession,
    data: ChangePasswordRequest,
) -> None:
    await password.change_password(
        db,
        session.user_id,
        session.sid,
        data.current_password,
        data.new_password,
    )


@router.post("/forgot_password", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(
    data: ForgotPasswordRequest, tasks: BackgroundTasks
) -> MessageResponse:
    if not settings.SMTP_HOST:
        raise UnavailableError()
    tasks.add_task(password.deliver_password_reset, data.email)
    return MessageResponse(message="If the account exists, a reset link will be sent")


@router.post("/reset_password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    db: DBSession,
    data: ResetPasswordRequest,
    response: Response,
    refresh_token: RefreshCookie = None,
) -> None:
    user_id = await password.reset_password(db, data.token, data.new_password)
    if auth.refresh_cookie_matches(refresh_token, user_id):
        response.delete_cookie(**COOKIE_OPTIONS)
