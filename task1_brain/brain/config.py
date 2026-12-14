"""All settings in one place. Everything can be changed with environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv() -> None:
    p = Path(".env")
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


_load_dotenv()


@dataclass(frozen=True)
class Settings:
    anthropic_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    fast_model: str = field(default_factory=lambda: os.getenv("BRAIN_FAST_MODEL", "claude-haiku-5-5"))
    answer_model: str = field(default_factory=lambda: os.getenv("BRAIN_ANSWER_MODEL", "claude-sonnet-5-5"))
    sitemap_url: str = field(default_factory=lambda: os.getenv(
        "BRAIN_SITEMAP_URL", "https://support.brilliantdirectories.com/support/sitemap.xml"))
    db_path: str = field(default_factory=lambda: os.getenv("BRAIN_DB", "brain.sqlite"))
    api_key: str = field(default_factory=lambda: os.getenv("BRAIN_API_KEY", ""))
    crawl_concurrency: int = field(default_factory=lambda: int(os.getenv("CRAWL_CONCURRENCY", "2")))
    crawl_min_delay: float = field(default_factory=lambda: float(os.getenv("CRAWL_MIN_DELAY_SEC", "1.0")))
    crawl_batch_size: int = field(default_factory=lambda: int(os.getenv("CRAWL_BATCH_SIZE", "25")))
    sync_every_hours: float = field(default_factory=lambda: float(os.getenv("SYNC_EVERY_HOURS", "24")))
    sync_on_schedule: bool = field(default_factory=lambda: os.getenv("SYNC_ON_SCHEDULE", "0") == "1")
    user_agent: str = "BrainBot/1.0 (+student capstone; polite crawler; contact: you@example.com)"
    # USD per 1M tokens (in, out)
    price_fast: tuple[float, float] = field(default_factory=lambda: (
        float(os.getenv("PRICE_FAST_IN", "1.0")), float(os.getenv("PRICE_FAST_OUT", "5.0"))))
    price_answer: tuple[float, float] = field(default_factory=lambda: (
        float(os.getenv("PRICE_ANSWER_IN", "3.0")), float(os.getenv("PRICE_ANSWER_OUT", "15.0"))))

    @property
    def offline(self) -> bool:
        return not self.anthropic_key


def get_settings() -> Settings:
    return Settings()
