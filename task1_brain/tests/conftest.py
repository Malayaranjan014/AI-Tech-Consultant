import os
import pytest

os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["CRAWL_MIN_DELAY_SEC"] = "0"


@pytest.fixture
def env(tmp_path):
    from brain.config import Settings
    from brain.db import DB
    from brain.llm import LLM
    s = Settings(db_path=str(tmp_path / "t.sqlite"), crawl_min_delay=0.0)
    db = DB(s.db_path)
    return s, db, LLM(s, db)
