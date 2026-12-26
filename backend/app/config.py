from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_SQLITE_PATH = REPO_ROOT / "twiggy_local.db"


def normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://") and "+psycopg" not in url and "+asyncpg" not in url:
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"
    direct_database_url: str = ""
    db_use_null_pool: bool | None = None
    app_env: str = "development"
    backend_base_url: str = "http://127.0.0.1:8000"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:6274,http://127.0.0.1:6274"

    # Order simulator transition offsets in seconds from PLACED:
    # ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED
    order_sim_offsets_sec: str = "15,45,90,150"
    delivery_speed_kmh: float = 25.0
    high_value_threshold_rupees: int = 2000
    confirmation_ttl_seconds: int = 300

    llm_provider: str = "groq"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_fallback_model: str = "openai/gpt-oss-20b"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    llm_max_output_tokens: int = 1024

    @property
    def normalized_database_url(self) -> str:
        return normalize_database_url(self.database_url)

    @property
    def normalized_direct_database_url(self) -> str:
        raw = self.direct_database_url.strip() or self.database_url
        return normalize_database_url(raw)

    @property
    def parsed_sim_offsets(self) -> tuple[int, int, int, int]:
        parts = [int(x.strip()) for x in self.order_sim_offsets_sec.split(",") if x.strip()]
        if len(parts) != 4:
            return (15, 45, 90, 150)
        return (parts[0], parts[1], parts[2], parts[3])

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
