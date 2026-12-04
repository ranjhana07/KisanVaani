"""Settings read from environment variables / .env. No credentials are hardcoded."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    postgres_user: str
    postgres_password: str
    postgres_db: str
    postgres_host: str = "localhost"
    postgres_port: int = 5433

    data_pack_dir: Path = Path("KisanVaani_Assignment/kisanvaani-data-pack")
    chroma_dir: Path = Path("data/chroma")
    embedding_model: str = "intfloat/multilingual-e5-small"
    tesseract_cmd: str = ""
    backend_url: str = "http://localhost:8000"

    def _abs(self, p: Path) -> Path:
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def data_pack(self) -> Path:
        return self._abs(self.data_pack_dir)

    @property
    def chroma_path(self) -> Path:
        return self._abs(self.chroma_dir)

    @property
    def conninfo(self) -> dict:
        return dict(
            user=self.postgres_user,
            password=self.postgres_password,
            dbname=self.postgres_db,
            host=self.postgres_host,
            port=self.postgres_port,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
