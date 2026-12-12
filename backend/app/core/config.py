"""Environment-based configuration (12-factor). Secrets come only from env/.env."""
import json
from functools import lru_cache
from typing import Annotated, List

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "LRMS"
    ENVIRONMENT: str = "development"          # development | uat | production
    API_V1_PREFIX: str = "/api/v1"
    LOG_LEVEL: str = "INFO"

    DATABASE_URL: str = "postgresql+psycopg2://lrrms:lrrms@localhost:5432/lrrms"
    APP_DB_HOST: str | None = None
    APP_DB_PORT: int = 5432
    APP_DB_NAME: str | None = None
    APP_DB_USER: str | None = None
    APP_DB_PASSWORD: str | None = None
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_RECYCLE: int = 1800

    JWT_SECRET_KEY: str = "CHANGE-ME-IN-ENV"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    PASSWORD_MIN_LENGTH: int = 8
    PASSWORD_EXPIRY_DAYS: int = 90
    MAX_FAILED_LOGINS: int = 5
    LOCKOUT_MINUTES: int = 15
    # Per network address, across all accounts: stops one address trying a password against many accounts, which
    # the per-account lockout above does not. Behind a reverse proxy, run uvicorn with --proxy-headers (and
    # --forwarded-allow-ips set to the proxy) so the address is the user's, not the proxy's. 0 = off.
    LOGIN_FAILURES_PER_ADDRESS: int = 20
    LOGIN_ADDRESS_WINDOW_MINUTES: int = 15

    # Self-service password reset: a one-time link sent by email.
    FRONTEND_URL: str = "http://localhost:5260"   # where the emailed reset link points (Vite dev port)
    PASSWORD_RESET_MINUTES: int = 30              # how long a reset link stays valid
    PASSWORD_RESET_MAX_PER_HOUR: int = 3          # reset emails per account per hour
    INVITE_LINK_HOURS: int = 48                   # how long an account invitation link stays valid
    ACCESS_REQUESTS_PER_HOUR: int = 5             # access requests accepted per network address per hour
    SMTP_HOST: str = ""                           # empty = no email; reset is then offered only in development
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""                           # e.g. "LRMS <no-reply@example.com>"
    SMTP_STARTTLS: bool = True

    # NoDecode: the environment value reaches split_origins as text, so a JSON array, one URL or a comma-separated
    # list all work (without it pydantic-settings insists on JSON and the app fails to start).
    CORS_ORIGINS: Annotated[List[str], NoDecode] = ["http://localhost:5173", "http://localhost"]

    UPLOAD_DIR: str = "/app/storage/uploads"
    OUTPUT_DIR: str = "/app/storage/outputs"
    MAX_UPLOAD_MB: int = 10
    MAX_UPLOAD_ROWS: int = 20000
    MAX_SCHEDULE_UPLOAD_ROWS: int = 150000   # bulk repayment schedules: one row per instalment per loan

    MAX_BATCH_LOANS: int = 5000              # bulk simulation: most loans one batch may cover
    BATCH_CHUNK_SIZE: int = 100              # loans simulated (and committed) per step of a background batch
    BATCH_ACTION_LIMIT: int = 500            # proposals saved / submitted per bulk request (the UI repeats calls)

    COMPANY_NAME: str = "Sample Vehicle Finance Ltd."
    COMPANY_ADDRESS: str = "Registered Office, City, State - PIN"
    COMPANY_LOGO_PATH: str = ""

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def split_origins(cls, v):
        """CORS_ORIGINS='["http://a","http://b"]', 'http://a' or 'http://a, http://b'."""
        if isinstance(v, str):
            text = v.strip()
            if text.startswith("["):
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"CORS_ORIGINS is not a valid JSON array: {exc}") from exc
                return [str(o).strip() for o in parsed if str(o).strip()]
            return [o.strip() for o in text.split(",") if o.strip()]
        return v

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() == "production"

    @property
    def is_development(self) -> bool:
        return self.ENVIRONMENT.lower() == "development"

    @property
    def password_reset_enabled(self) -> bool:
        """Needs a way to deliver the link: SMTP, or (development only) the server log."""
        return bool(self.SMTP_HOST) or self.is_development

    @property
    def sqlalchemy_url(self) -> URL:
        """Build the Docker PostgreSQL URL from fields so special password characters are escaped safely."""
        if self.APP_DB_HOST:
            if self.APP_DB_NAME is None or self.APP_DB_USER is None or self.APP_DB_PASSWORD is None:
                raise ValueError("APP_DB_NAME, APP_DB_USER and APP_DB_PASSWORD are required with APP_DB_HOST")
            return URL.create(
                "postgresql+psycopg2",
                username=self.APP_DB_USER,
                password=self.APP_DB_PASSWORD,
                host=self.APP_DB_HOST,
                port=self.APP_DB_PORT,
                database=self.APP_DB_NAME,
            )
        return make_url(self.DATABASE_URL)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.is_production and (s.JWT_SECRET_KEY == "CHANGE-ME-IN-ENV" or len(s.JWT_SECRET_KEY) < 32):
        raise RuntimeError("JWT_SECRET_KEY must be set to a strong value (>=32 chars) in production")
    return s


settings = get_settings()
