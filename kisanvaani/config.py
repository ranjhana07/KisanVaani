"""Settings read from environment variables / .env. No credentials are hardcoded."""
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    # Empty by default so the speech service, which has no database, does not need the database
    # credentials. Every service that does use the database gets them from .env (docker compose
    # refuses to start without them) and `conninfo` fails clearly if they are missing.
    postgres_user: str = ""
    postgres_password: str = ""
    postgres_db: str = ""
    postgres_host: str = "localhost"
    postgres_port: int = 5433

    data_pack_dir: Path = Path("KisanVaani_Assignment/kisanvaani-data-pack")
    chroma_dir: Path = Path("data/chroma")
    embedding_model: str = "intfloat/multilingual-e5-small"
    # Multi-query retrieval (always on): questions farmers could ask, per knowledge section.
    question_bank_file: Path = Path("data/question_bank.json")  # scripts/build_question_bank.py
    tesseract_cmd: str = ""
    backend_url: str = "http://localhost:8000"

    # Gemini intent classification. Empty key -> deterministic keyword routing only.
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.8-flash"
    gemini_timeout_s: float = 10.0  # the Gemini API rejects deadlines under 10 s
    intent_min_confidence: float = 0.6

    # Expert hand-off records (append-only JSON lines), written by the expert escalation agent.
    escalations_file: Path = Path("data/escalations/handoffs.jsonl")

    # Speech to text: AI4Bharat IndicConformer (Hindi, Marathi, Telugu, Tamil; local CPU). Gated model,
    # downloaded once with the developer's Hugging Face login; loaded once, on first use, from the
    # Hugging Face cache only: no download happens while answering a request.
    stt_max_bytes: int = 10 * 1024 * 1024
    stt_max_seconds: float = 60.0
    stt_indic_model: str = "ai4bharat/indic-conformer-600m-multilingual"
    stt_indic_decoding: str = "ctc"  # "ctc" (fast, gives a confidence) or "rnnt"
    # English speech (IndicConformer has none): faster-whisper, int8 on CPU, local cache only,
    # loaded only when English is first spoken.
    stt_english_model: str = "small"

    # Speech microservice (services/speech). Set to its base URL (e.g. http://speech:8100) and the API
    # service calls it over HTTP instead of loading the models itself; empty means in-process, which is
    # how the tests and a single-machine dev run work.
    speech_service_url: str = ""
    speech_service_timeout_s: float = 120.0  # a cold voice load plus a long answer

    # Languages with voice switched on (speech to text and read-aloud answers), comma-separated.
    # Tamil only for now; the other languages' code stays and is switched on by listing them here.
    voice_languages: str = "ta"

    @property
    def voice_on(self) -> set[str]:
        return {x.strip() for x in self.voice_languages.split(",") if x.strip()}

    # Text to speech (Meta MMS-TTS voices, local CPU), loaded once per language from the local cache.
    tts_local_files_only: bool = True
    tts_max_chars: int = 1500
    tts_audio_format: str = "mp3"  # "mp3" (32 kbps mono, small for phones) or "wav" (16-bit PCM)
    tts_mp3_kbps: int = 32

    def _abs(self, p: Path) -> Path:
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def data_pack(self) -> Path:
        return self._abs(self.data_pack_dir)

    @property
    def escalations_path(self) -> Path:
        return self._abs(self.escalations_file)

    @property
    def chroma_path(self) -> Path:
        return self._abs(self.chroma_dir)

    @property
    def question_bank_path(self) -> Path:
        return self._abs(self.question_bank_file)

    @property
    def conninfo(self) -> dict:
        missing = [n for n in ("postgres_user", "postgres_password", "postgres_db") if not getattr(self, n)]
        if missing:
            raise RuntimeError(f"Database settings missing: {', '.join(m.upper() for m in missing)} "
                               "(set them in .env)")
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
