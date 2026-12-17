from typing import Literal, Self

from pydantic import (
    AnyHttpUrl,
    EmailStr,
    Field,
    PositiveInt,
    SecretStr,
    TypeAdapter,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    DATABASE_URI: SecretStr
    DB_TIMEOUT_SECONDS: PositiveInt = 5

    METRICS_TOKEN: SecretStr | None = Field(default=None, min_length=32)
    HOLD_BUCKET_CAPACITY: int = Field(default=5, ge=1, le=100)
    HOLD_REFILL_SECONDS: int = Field(default=12, ge=1, le=3600)

    REDIS_URL: SecretStr
    REDIS_TIMEOUT_SECONDS: PositiveInt = 2

    ACCESS_TOKEN_SECRET: SecretStr
    REFRESH_TOKEN_SECRET: SecretStr
    ALGORITHM: Literal["HS256"] = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: PositiveInt
    REFRESH_TOKEN_EXPIRE_DAYS: PositiveInt
    REFRESH_TOKEN_IDLE_DAYS: PositiveInt = 7
    SINGLE_DEVICE_LOGIN: bool
    MAX_SESSIONS: PositiveInt = 10
    COOKIE_SECURE: bool
    AUTH_REQUESTS_PER_MINUTE: PositiveInt

    CORS_ORIGINS: str = "http://localhost:5173"
    APP_URL: AnyHttpUrl | None = None
    SMTP_HOST: str = ""
    SMTP_PORT: int = Field(default=587, ge=1, le=65535)
    SMTP_USER: str = ""
    SMTP_PASSWORD: SecretStr = SecretStr("")
    SMTP_FROM: str = ""
    SMTP_STARTTLS: bool = True
    SMTP_TIMEOUT_SECONDS: PositiveInt = 10

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    @model_validator(mode="after")
    def validate_tokens(self) -> Self:
        for secret in (self.ACCESS_TOKEN_SECRET, self.REFRESH_TOKEN_SECRET):
            if len(secret.get_secret_value().strip()) < 32:
                raise ValueError("Signing keys require at least 32 characters")
        if self.ACCESS_TOKEN_SECRET == self.REFRESH_TOKEN_SECRET:
            raise ValueError("Access and refresh token secrets must differ")
        refresh_days = min(self.REFRESH_TOKEN_EXPIRE_DAYS, self.REFRESH_TOKEN_IDLE_DAYS)
        if self.ACCESS_TOKEN_EXPIRE_MINUTES >= refresh_days * 24 * 60:
            raise ValueError(
                "Access token lifetime must be shorter than the refresh lifetime"
            )
        return self

    @model_validator(mode="after")
    def validate_password_recovery(self) -> Self:
        if not self.SMTP_HOST:
            return self

        url = self.APP_URL
        if not self.SMTP_FROM or not url:
            raise ValueError("Configure SMTP_FROM and APP_URL for password recovery")
        self.SMTP_FROM = TypeAdapter(EmailStr).validate_python(self.SMTP_FROM)
        if bool(self.SMTP_USER) != bool(self.SMTP_PASSWORD.get_secret_value()):
            raise ValueError("Supply both SMTP_USER and SMTP_PASSWORD or neither")

        local_hosts = {"localhost", "127.0.0.1", "::1", "[::1]"}
        if not self.SMTP_STARTTLS and self.SMTP_HOST not in local_hosts:
            raise ValueError("Remote SMTP requires STARTTLS")
        if (
            url.username
            or url.password
            or url.query is not None
            or url.fragment is not None
        ):
            raise ValueError("APP_URL must not contain credentials, query or fragment")
        if url.scheme != "https" and url.host not in local_hosts:
            raise ValueError("Remote password reset links require HTTPS")
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


settings = Settings()  # type: ignore
