"""Isolate all test databases and credentials from the local demo."""
import os
import tempfile
from pathlib import Path

TEST_DIR = Path(tempfile.mkdtemp(prefix="popcorn-tests-"))
os.environ["DATABASE_URL"] = "sqlite:///" + (TEST_DIR / "resolver.db").as_posix()
os.environ["CHECKPOINT_DB_PATH"] = str(TEST_DIR / "graph.db")
os.environ["MANAGER_PIN"] = "4090"
os.environ["ADVISOR_PIN"] = "2040"
os.environ["AUTH_SECRET_KEY"] = "test-only-signing-key-do-not-deploy-123456789"
for key in ("ARC_API_BASE_URL", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
    os.environ.pop(key, None)
