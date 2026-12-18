import os
from pathlib import Path

import pytest

TEST_ROOT = Path(__file__).resolve().parent / ".tmp"
TEST_ROOT.mkdir(exist_ok=True)

os.environ["LLM_MODE"] = "fake"
os.environ["DATABASE_URL"] = f"sqlite:///{(TEST_ROOT / 'test.db').as_posix()}"
os.environ["CHROMA_MODE"] = "embedded"
os.environ["CHROMA_PATH"] = str(TEST_ROOT / "chroma")
os.environ["CELERY_EAGER"] = "true"
os.environ["REDIS_URL"] = "redis://localhost:6379/0"
os.environ["OPENAI_API_KEY"] = ""
os.environ["ANTHROPIC_API_KEY"] = ""


@pytest.fixture(autouse=True)
def fresh_runtime(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    chroma_path = tmp_path / "chroma"
    monkeypatch.setenv("LLM_MODE", "fake")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("CHROMA_MODE", "embedded")
    monkeypatch.setenv("CHROMA_PATH", str(chroma_path))
    monkeypatch.setenv("CELERY_EAGER", "true")

    from app.config import reset_settings
    from app.db.session import init_db, reset_engine
    from app.memory.store import reset_memory_store
    from app.orchestration.graph import reset_graph

    reset_settings()
    reset_engine()
    reset_memory_store()
    reset_graph()
    init_db()
    yield
    reset_graph()
    reset_memory_store()
    reset_engine()
    reset_settings()
