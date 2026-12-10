from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://docintel:docintel@localhost:5432/docintel"
    redis_url: str = "redis://localhost:6379/0"
    storage_dir: Path = Path("./data/uploads")
    cors_origins: str = "http://localhost:3000"

    api_key: str = ""

    llm_provider: str = "anthropic"  # anthropic | openai | heuristic
    # Optional: when empty the SDK falls back to the ANTHROPIC_API_KEY env var or an `ant auth login` profile.
    anthropic_api_key: str = ""
    llm_model: str = "claude-opus-5-5"
    # OpenAI provider. When the key is empty the SDK falls back to the OPENAI_API_KEY env var.
    openai_api_key: str = ""
    openai_model: str = "gpt-5.4-mini"
    openai_reasoning_effort: str = "low"  # empty for models that do not take reasoning_effort
    llm_max_chars_per_call: int = 60_000

    embeddings_provider: str = "fastembed"  # fastembed | fake
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384

    max_upload_mb: int = 50
    max_pdf_pages: int = 2000

    ocr_lang: str = "eng"
    ocr_min_confidence: float = 60.0
    ocr_workers: int = 4
    # A PDF page with fewer extractable characters than this is treated as scanned.
    min_text_chars_per_page: int = 25

    # Money comparisons tolerate this absolute difference (rounding).
    amount_tolerance: float = 0.02

    inline_jobs: bool = False

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
