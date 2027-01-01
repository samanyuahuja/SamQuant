"""Tests for cash, position, fee, and valuation accounting."""

from __future__ import annotations

import pandas as pd
import pytest

from samquant.engine.order import Order, OrderSide
from samquant.engine.portfolio import (
    InsufficientCashError,
    InsufficientPositionError,
    Portfolio,
    PortfolioError,
)


def test_buy_and_sell_update_cash_positions_and_fees() -> None:
    portfolio = Portfolio(initial_cash=1_000.0, commission_rate=0.01, fixed_fee=1.0)
    timestamp = pd.Timestamp("2024-01-02")

    buy = portfolio.execute(Order("AAPL", OrderSide.BUY, 2), 100.0, timestamp)
    sell = portfolio.execute(Order("AAPL", OrderSide.SELL, 1), 110.0, timestamp)

    assert buy.fee == pytest.approx(3.0)
    assert sell.fee == pytest.approx(2.1)
    assert portfolio.cash == pytest.approx(904.9)
    assert portfolio.positions == {"AAPL": 1.0}
    assert portfolio.total_value({"AAPL": 120.0}) == pytest.approx(1_024.9)
    assert portfolio.trades == (buy, sell)


def test_buy_preserves_small_positive_cash_balance() -> None:
    portfolio = Portfolio(initial_cash=1.0)
    price = 1.0 - 2**-36
    portfolio.execute(Order("AAPL", OrderSide.BUY, 1), price, pd.Timestamp("2024-01-02"))

    assert portfolio.cash == 2**-36


def test_buy_rejects_insufficient_cash_including_fees() -> None:
    portfolio = Portfolio(initial_cash=100.0, commission_rate=0.01)

    with pytest.raises(InsufficientCashError, match="only 100.00 is available"):
        portfolio.execute(
            Order("AAPL", OrderSide.BUY, 1),
            price=100.0,
            timestamp=pd.Timestamp("2024-01-02"),
        )


def test_fee_calculation_rejects_overflow() -> None:
    portfolio = Portfolio(
        initial_cash=1e308,
        commission_rate=1.0,
        fixed_fee=1e308,
    )

    with pytest.raises(PortfolioError, match="Calculated fee must be finite"):
        portfolio.calculate_fee(1e308)


def test_buy_quantity_overflow_leaves_portfolio_unchanged() -> None:
    portfolio = Portfolio(initial_cash=10.0)
    timestamp = pd.Timestamp("2024-01-02")
    order = Order("AAPL", OrderSide.BUY, 1e308)
    first_trade = portfolio.execute(order, 1e-308, timestamp)
    cash = portfolio.cash

    with pytest.raises(PortfolioError, match="Position quantity must be finite"):
        portfolio.execute(order, 1e-308, timestamp)

    assert portfolio.cash == cash
    assert portfolio.positions == {"AAPL": 1e308}
    assert portfolio.trades == (first_trade,)


def test_sell_rejects_quantity_above_current_position() -> None:
    portfolio = Portfolio(initial_cash=1_000.0)

    with pytest.raises(InsufficientPositionError, match="only 0 is held"):
        portfolio.execute(
            Order("AAPL", OrderSide.SELL, 1),
            price=100.0,
            timestamp=pd.Timestamp("2024-01-02"),
        )


def test_tiny_sell_without_inventory_does_not_create_cash() -> None:
    portfolio = Portfolio(initial_cash=10.0)

    with pytest.raises(InsufficientPositionError, match="only 0 is held"):
        portfolio.execute(
            Order("AAPL", OrderSide.SELL, 1e-11),
            1e13,
            pd.Timestamp("2024-01-02"),
        )

    assert portfolio.cash == 10.0
    assert not portfolio.trades


def test_sale_cash_overflow_leaves_portfolio_unchanged() -> None:
    portfolio = Portfolio(initial_cash=1e308)
    timestamp = pd.Timestamp("2024-01-02")
    purchase = portfolio.execute(Order("AAPL", OrderSide.BUY, 1), 1.0, timestamp)

    with pytest.raises(PortfolioError, match="Cash balance must be finite"):
        portfolio.execute(Order("AAPL", OrderSide.SELL, 1), 1e308, timestamp)

    assert portfolio.cash == 1e308
    assert portfolio.positions == {"AAPL": 1.0}
    assert portfolio.trades == (purchase,)


def test_execute_rejects_non_order_input() -> None:
    portfolio = Portfolio(initial_cash=1_000.0)

    with pytest.raises(PortfolioError, match="must be an Order"):
        portfolio.execute(  # type: ignore[arg-type]
            "AAPL",
            price=100.0,
            timestamp=pd.Timestamp("2024-01-02"),
        )


def test_execute_normalizes_invalid_timestamp_errors() -> None:
    portfolio = Portfolio(initial_cash=1_000.0)

    with pytest.raises(PortfolioError, match="timestamp must be valid"):
        portfolio.execute(
            Order("AAPL", OrderSide.BUY, 1),
            price=100.0,
            timestamp="not-a-date",  # type: ignore[arg-type]
        )


def test_positions_property_cannot_mutate_portfolio_state() -> None:
    portfolio = Portfolio(initial_cash=1_000.0)
    portfolio.execute(
        Order("AAPL", OrderSide.BUY, 1),
        price=100.0,
        timestamp=pd.Timestamp("2024-01-02"),
    )

    positions = portfolio.positions
    positions["AAPL"] = 999.0

    assert portfolio.positions == {"AAPL": 1.0}


def test_valuation_requires_a_valid_price_for_every_position() -> None:
    portfolio = Portfolio(initial_cash=1_000.0)
    portfolio.execute(
        Order("AAPL", OrderSide.BUY, 1),
        price=100.0,
        timestamp=pd.Timestamp("2024-01-02"),
    )

    with pytest.raises(PortfolioError, match="Missing prices"):
        portfolio.total_value({})

    with pytest.raises(PortfolioError, match="finite and positive"):
        portfolio.total_value({"AAPL": float("nan")})


@pytest.mark.parametrize("prices", [None, ["AAPL"]])
def test_valuation_rejects_non_mapping_prices(prices: object) -> None:
    portfolio = Portfolio(initial_cash=1_000.0)

    with pytest.raises(PortfolioError, match="Prices must be a mapping"):
        portfolio.total_value(prices)  # type: ignore[arg-type]


def test_valuation_rejects_non_text_price_symbols() -> None:
    portfolio = Portfolio(initial_cash=1_000.0)

    with pytest.raises(PortfolioError, match="symbols must be strings"):
        portfolio.total_value({1: 100.0})  # type: ignore[dict-item]


def test_valuation_rejects_empty_price_symbols() -> None:
    portfolio = Portfolio(initial_cash=1_000.0)

    with pytest.raises(PortfolioError, match="symbols cannot be empty"):
        portfolio.total_value({"   ": 100.0})


def test_valuation_rejects_duplicate_normalized_symbols() -> None:
    portfolio = Portfolio(initial_cash=1_000.0)

    with pytest.raises(PortfolioError, match="unique after normalization"):
        portfolio.total_value({"AAPL": 100.0, " aapl ": 101.0})


def test_valuation_rejects_overflowed_market_value() -> None:
    portfolio = Portfolio(initial_cash=10.0)
    timestamp = pd.Timestamp("2024-01-02")
    portfolio.execute(Order("AAPL", OrderSide.BUY, 1), 1.0, timestamp)
    portfolio.execute(Order("MSFT", OrderSide.BUY, 1), 1.0, timestamp)

    with pytest.raises(PortfolioError, match="Market value must be finite"):
        portfolio.market_value({"AAPL": 1e308, "MSFT": 1e308})


def test_valuation_rejects_overflowed_total_value() -> None:
    portfolio = Portfolio(initial_cash=1e308)
    portfolio.execute(
        Order("AAPL", OrderSide.BUY, 1),
        price=1.0,
        timestamp=pd.Timestamp("2024-01-02"),
    )

    with pytest.raises(PortfolioError, match="Total portfolio value must be finite"):
        portfolio.total_value({"AAPL": 1e308})
