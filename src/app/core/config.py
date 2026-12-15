from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    DATABASE_URL: SecretStr
    PG_PASSWORD: SecretStr

    REDIS_URL: str

    ACCESS_TOKEN_SECRET: SecretStr
    REFRESH_TOKEN_SECRET: SecretStr
    ALGORITHM: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int
    REFRESH_TOKEN_EXPIRE_DAYS: int
    SINGLE_DEVICE_LOGIN: bool

    COOKIE_SECURE: bool
    AUTH_REQUESTS_PER_MINUTE: int

    CORS_ORIGINS: list[str] = ["http://localhost:5173"]

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=True, extra="ignore"
    )

    @model_validator(mode="before")
    def validate_database_url(cls, values: dict) -> dict:
        database_url = values.get("DATABASE_URL")
        pg_password = values.get("PG_PASSWORD")

        if database_url and pg_password:
            # Replace the placeholder in DATABASE_URL with the actual password
            values["DATABASE_URL"] = database_url.replace(
                "REPLACE_WITH_LOCAL_POSTGRES_PASSWORD", pg_password.get_secret_value()
            )

        return values

    @model_validator(mode="before")
    def spearate_token_keys(cls, values: dict) -> None:
        access_token_key = values.get("ACCESS_TOKEN_KEY")
        refresh_token_key = values.get("REFRESH_TOKEN_KEY")
        if (
            access_token_key
            and refresh_token_key
            and access_token_key == refresh_token_key
        ):
            print(
                "ACCESS_TOKEN_KEY and REFRESH_TOKEN_KEY are the same. It's recommended to use different keys for better security."
            )


settings = Settings()  # type:ignore[assignment]
