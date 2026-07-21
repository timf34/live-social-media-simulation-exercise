import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_tmpdir = tempfile.mkdtemp(prefix="signal-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmpdir}/test.db"
os.environ["MOCK_LLM"] = "1"

import pytest  # noqa: E402

import seed  # noqa: E402
from models import SessionLocal  # noqa: E402


@pytest.fixture(scope="session")
def seeded_db():
    seed.seed()
    return None


@pytest.fixture()
def client(seeded_db):
    from app import app

    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c
    SessionLocal.remove()


@pytest.fixture()
def session(seeded_db):
    s = SessionLocal()
    yield s
    SessionLocal.remove()
