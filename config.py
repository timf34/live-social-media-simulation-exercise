import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "openai/gpt-5.4-mini").strip()
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
MOCK_LLM = os.environ.get("MOCK_LLM", "").strip() in ("1", "true", "yes")

DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{BASE_DIR / 'signal.db'}")


def use_mock_llm() -> bool:
    return MOCK_LLM or not OPENROUTER_API_KEY
