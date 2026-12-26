from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import get_session_factory, reset_engine
from app.main import create_app
from app.models import Base
from scripts.seed import seed_database


@pytest.fixture()
def seeded_db(tmp_path: Path) -> Generator[str, None, None]:
    db_file = tmp_path / "test_twiggy.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    engine = reset_engine(db_url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_database(session)
    yield db_url
    engine.dispose()


@pytest.fixture()
def client(seeded_db: str) -> Generator[TestClient, None, None]:
    app = create_app()
    with TestClient(app) as tc:
        yield tc


@pytest.fixture()
def db_session(seeded_db: str) -> Generator[Session, None, None]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
