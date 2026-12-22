"""Configuration settings for Takhedrology bot.

Implemented without external Pydantic dependencies.
"""

import os
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class Settings:
    """Application settings loaded from environment variables.
    Mirrors the original pydantic‑based Settings API but uses only the
    standard library. All defaults match the original values.
    """

    # Bot Configuration
    bot_token: str = field(default_factory=lambda: os.getenv("BOT_TOKEN", "test"))

    # Database Configuration
    database_url: str = field(default_factory=lambda: os.getenv(
        "DATABASE_URL", "sqlite+aiosqlite:///data/takhedrology.db"
    ))

    # Admin Configuration – parsed from ADMIN_IDS env var if present
    admin_ids: List[int] = field(default_factory=list)

    # Logging Configuration
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    log_file: Optional[str] = field(default_factory=lambda: os.getenv("LOG_FILE"))

    # AI Configuration (Optional)
    openai_api_key: Optional[str] = field(default_factory=lambda: os.getenv("OPENAI_API_KEY"))
    ai_model: str = field(default_factory=lambda: os.getenv("AI_MODEL", "gpt-4"))

    # Media Configuration
    media_upload_dir: str = field(default_factory=lambda: os.getenv("MEDIA_UPLOAD_DIR", "data/uploads"))
    media_max_size_mb: int = field(default_factory=lambda: int(os.getenv("MEDIA_MAX_SIZE_MB", "50")))

    # Development Configuration – booleans parsed from env strings
    debug: bool = field(default_factory=lambda: os.getenv("DEBUG", "False").lower() in ("true", "1", "yes"))
    dev_mode: bool = field(default_factory=lambda: os.getenv("DEV_MODE", "False").lower() in ("true", "1", "yes"))
    prototype_topic_ids: List[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        # Parse ADMIN_IDS if supplied via environment (string or int)
        env_admin = os.getenv("ADMIN_IDS")
        if env_admin is not None:
            # Accept comma‑separated list or single integer
            if isinstance(env_admin, str):
                self.admin_ids = [int(x.strip()) for x in env_admin.split(",") if x.strip()]
            else:
                # Unexpected type, keep as‑is (should be string)
                self.admin_ids = list(self.admin_ids)
        # Parse prototype_topic_ids if supplied via env variable (comma‑separated)
        env_proto = os.getenv("PROTOTYPE_TOPIC_IDS")
        if env_proto:
            self.prototype_topic_ids = [int(x.strip()) for x in env_proto.split(",") if x.strip()]

    @property
    def is_production(self) -> bool:
        """Check if running in production mode."""
        return not self.dev_mode and not self.debug

    @property
    def admin_id_set(self) -> set[int]:
        """Return admin IDs as a set for fast lookup."""
        return set(self.admin_ids)



# Global settings instance
settings = Settings()  # type: ignore[call-arg]  # populated from env vars
