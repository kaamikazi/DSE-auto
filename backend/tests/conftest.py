import os
import sys
import tempfile
from collections.abc import Generator
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

# Several tests exercise the operator scripts in the repository-level ``scripts/`` folder.
# Put the repository root on the import path so ``pytest`` works from ``backend/`` on a
# fresh clone without a manually exported PYTHONPATH.
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

TEST_DB = Path(tempfile.gettempdir()) / f"dse_autotrader_pytest_{os.getpid()}.db"
os.environ.update(
    {
        "APP_ENV": "test",
        "DATABASE_URL": f"sqlite:///{TEST_DB.as_posix()}",
        "DATABASE_ROLE": "test",
        "TRADING_MODE": "paper",
        "LIVE_TRADING_ENABLED": "false",
        "DATA_PRIMARY_PROVIDER": "mock",
        "DATA_SECONDARY_PROVIDER": "csv",
        "API_SECRET_KEY": "test-secret-key-at-least-32-characters",
        "REVIEWER_API_SECRET_KEY": "development-reviewer-secret-change-me",
    }
)

from app.core.config import get_settings  # noqa: E402
from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def clean_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    # Keep provider fallbacks isolated from operational/imported CSV evidence. Without
    # this boundary, order-approval tests can consume a stale file left by a prior
    # paper-session exercise and correctly (but nondeterministically) fail closed.
    monkeypatch.setattr(get_settings(), "CSV_DATA_DIR", tmp_path / "csv")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture
def db():  # type: ignore[no-untyped-def]
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"X-API-Key": "test-secret-key-at-least-32-characters"}


BDSHARE_CONTRACT_FUNCTIONS = (
    "get_current_trading_code",
    "get_hist_data",
    "get_current_trade_data",
    "get_dsex_data",
    "get_market_depth_data",
)


@pytest.fixture
def bdshare_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Return the real ``bdshare`` package, or an offline stub when the extra is absent.

    ``bdshare`` lives in the optional ``providers`` extra, so a plain test install does not
    have it. The stub only mirrors the public functions and the endpoint variables that
    ``BDShareProvider`` touches; every function returns ``None`` unless a test patches it.
    Tests that must verify the real package should use ``pytest.importorskip`` instead.
    """
    try:
        import bdshare  # type: ignore[import-untyped]
    except ImportError:
        pass
    else:
        return bdshare  # type: ignore[no-any-return]

    package = ModuleType("bdshare")
    util = ModuleType("bdshare.util")
    provider_vars = ModuleType("bdshare.util.vars")
    provider_vars.DSE_URL = "https://dsebd.org/"  # type: ignore[attr-defined]
    provider_vars.DSE_ALT_URL = "https://dsebd.com.bd/"  # type: ignore[attr-defined]
    util.vars = provider_vars  # type: ignore[attr-defined]
    package.util = util  # type: ignore[attr-defined]
    for name in BDSHARE_CONTRACT_FUNCTIONS:
        setattr(package, name, MagicMock(name=f"bdshare.{name}", return_value=None))
    monkeypatch.setitem(sys.modules, "bdshare", package)
    monkeypatch.setitem(sys.modules, "bdshare.util", util)
    monkeypatch.setitem(sys.modules, "bdshare.util.vars", provider_vars)
    return package
