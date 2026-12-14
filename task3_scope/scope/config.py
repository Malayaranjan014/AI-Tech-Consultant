import os
from dataclasses import dataclass, field
from pathlib import Path


def _dotenv() -> None:
    p = Path(".env")
    if p.exists():
        for ln in p.read_text().splitlines():
            if ln.strip() and not ln.startswith("#") and "=" in ln:
                k, v = ln.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_dotenv()
_e = os.getenv


@dataclass(frozen=True)
class Settings:
    key: str = field(default_factory=lambda: _e("ANTHROPIC_API_KEY", ""))
    fast: str = field(default_factory=lambda: _e("SCOPE_FAST_MODEL", "claude-haiku-5-5"))      # chunk extraction, feasibility
    smart: str = field(default_factory=lambda: _e("SCOPE_SMART_MODEL", "claude-sonnet-5-5"))   # merge, estimate, writing, review
    brain_url: str = field(default_factory=lambda: _e("BRAIN_URL", "http://localhost:8001"))
    brain_key: str = field(default_factory=lambda: _e("BRAIN_API_KEY", ""))
    rate: float = field(default_factory=lambda: float(_e("HOURLY_RATE_USD", "50")))
    contingency: float = field(default_factory=lambda: float(_e("CONTINGENCY", "0.15")))
    data_dir: str = field(default_factory=lambda: _e("SCOPE_DATA_DIR", "./data"))
    chunk_chars: int = 8000
    chunk_overlap_lines: int = 3
    price_fast: tuple[float, float] = field(default_factory=lambda: (float(_e("PRICE_FAST_IN", "1")), float(_e("PRICE_FAST_OUT", "5"))))
    price_smart: tuple[float, float] = field(default_factory=lambda: (float(_e("PRICE_SMART_IN", "3")), float(_e("PRICE_SMART_OUT", "15"))))
