from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Database
    DATABASE_URI: str
    PGPASSWORD: SecretStr

    # Redis
    REDIS_URL: str
    REDIS_PASSWORD: SecretStr

    # Authentication
    SECRET_KEY: SecretStr
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    SINGLE_SESSION_PER_USER: bool = False
    COOKIE_SECURE: bool = False
    AUTH_REQUESTS_PER_MINUTE: int = 30

    # CORS
    CORS_ORIGINS: str = "http://localhost:5173"

    # Email
    MAIL_OUTBOX: str = ""
    SMTP_FROM: str = "slotlock@localhost"
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_STARTTLS: bool = True
    SMTP_USER: str = ""
    SMTP_PASSWORD: SecretStr = SecretStr("")

    # Environment configuration
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings() # type: ignore
