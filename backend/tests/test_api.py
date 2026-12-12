from datetime import UTC, date, datetime

import pytest

import app.api.routes as routes
from app.data.providers.mock import MockProvider
from app.schemas.market import HistoricalBar, TimestampProvenance


def test_startup_and_health(client) -> None:  # type: ignore[no-untyped-def]
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["trading_mode"] == "paper"
    assert response.json()["live_trading_enabled"] is False


def test_protected_write_requires_api_key(client) -> None:  # type: ignore[no-untyped-def]
    response = client.post("/api/v1/risk/emergency-stop")
    assert response.status_code == 401


def test_emergency_stop_blocks_proposal(client, auth_headers) -> None:  # type: ignore[no-untyped-def]
    assert client.post("/api/v1/risk/emergency-stop", headers=auth_headers).status_code == 200
    payload = {
        "idempotency_key": "api-order-123",
        "symbol": "GP",
        "side": "buy",
        "quantity": 10,
        "limit_price": "100",
        "current_price": "100",
        "data_timestamp": datetime.now(UTC).isoformat(),
        "average_daily_volume": 100000,
    }
    response = client.post("/api/v1/orders/proposals", json=payload, headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["status"] == "risk_rejected"


def test_mock_backtest_endpoint(client) -> None:  # type: ignore[no-untyped-def]
    response = client.post("/api/v1/backtests", json={"symbol": "GP", "strategy": "buy_hold"})
    assert response.status_code == 200
    assert response.json()["assumptions"]["next_bar_execution"] is True


class _UnknownTimestampProvider(MockProvider):
    """Mock history whose timestamps have no provenance, so inline quality evidence fails."""

    def get_history(self, symbol: str, start: date, end: date) -> list[HistoricalBar]:
        return [
            bar.model_copy(update={"timestamp_provenance": TimestampProvenance.UNKNOWN})
            for bar in super().get_history(symbol, start, end)
        ]


def test_backtest_withholds_every_strategy_result_when_quality_fails(  # type: ignore[no-untyped-def]
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes, "create_provider", lambda *_: _UnknownTimestampProvider())
    response = client.post(
        "/api/v1/backtests",
        json={"symbol": "GP", "strategy": "ma_crossover", "parameters": {"fast": 20, "slow": 50}},
    )
    assert response.status_code == 200
    report = response.json()
    assert report["strategy_results_visible"] is False
    assert report["result_withheld_reason"]
    assert report["metrics"] == {}
    assert report["trades"] == []
    assert report["equity_curve"] == []
    assert report["walk_forward"] == []
    assert report["sensitivity"] == []


def test_order_market_facts_are_rederived_server_side(client, auth_headers) -> None:  # type: ignore[no-untyped-def]
    payload = {
        "idempotency_key": "api-server-validation-1",
        "symbol": "ACI",
        "side": "buy",
        "quantity": 10,
        "limit_price": "1",
        "current_price": "1",
        "data_timestamp": datetime.now(UTC).isoformat(),
        "data_quality_status": "valid",
    }
    response = client.post("/api/v1/orders/proposals", json=payload, headers=auth_headers)
    assert response.status_code == 200
    snapshot = response.json()["risk_decision"]["input_snapshot"]
    assert snapshot["current_price"] != "1"
    assert "PRICE_DEVIATION" in response.json()["risk_decision"]["reason_codes"]
