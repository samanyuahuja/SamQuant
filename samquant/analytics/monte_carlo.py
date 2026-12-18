"""Reproducible Monte Carlo simulations for fixed-weight portfolios."""

from __future__ import annotations

from dataclasses import dataclass
from numbers import Integral, Real

import numpy as np
import pandas as pd

_MAX_HORIZON = 756
_MAX_SIMULATIONS = 1_000


class MonteCarloError(ValueError):
    """Raised when simulation inputs are invalid."""


@dataclass(frozen=True)
class MonteCarloResult:
    """Simulated paths and ending-value statistics."""

    paths: pd.DataFrame
    ending_values: pd.Series
    median_ending_value: float
    mean_ending_value: float
    probability_below_start: float
    percentile_5: float
    percentile_95: float


def simulate_portfolio(
    asset_returns: pd.DataFrame,
    weights: pd.Series,
    *,
    initial_value: float,
    horizon: int,
    simulations: int,
    seed: int,
) -> MonteCarloResult:
    """Simulate correlated daily returns using historical mean and covariance."""
    if not isinstance(asset_returns, pd.DataFrame):
        raise MonteCarloError("Asset returns must be a pandas DataFrame.")
    if not isinstance(weights, pd.Series):
        raise MonteCarloError("Weights must be a pandas Series.")
    if asset_returns.empty or len(asset_returns) < 2:
        raise MonteCarloError("Monte Carlo simulation needs historical returns.")
    if asset_returns.index.has_duplicates:
        raise MonteCarloError("Asset returns cannot contain duplicate observations.")
    if not asset_returns.index.is_monotonic_increasing:
        raise MonteCarloError("Asset returns must be ordered by observation.")
    if any(
        not pd.api.types.is_numeric_dtype(dtype)
        or pd.api.types.is_bool_dtype(dtype)
        for dtype in asset_returns.dtypes
    ):
        raise MonteCarloError("Asset returns must contain finite numeric values.")
    if np.iscomplexobj(asset_returns.to_numpy()):
        raise MonteCarloError("Asset returns must be real-valued.")
    if not np.isfinite(asset_returns.to_numpy(dtype=float, na_value=np.nan)).all():
        raise MonteCarloError("Asset returns must contain finite numeric values.")
    if (asset_returns <= -1.0).any().any():
        raise MonteCarloError("Asset returns must be greater than -1.")
    if (
        isinstance(initial_value, bool)
        or not isinstance(initial_value, Real)
        or not np.isfinite(initial_value)
        or initial_value <= 0
        or isinstance(horizon, bool)
        or not isinstance(horizon, Integral)
        or horizon <= 0
        or isinstance(simulations, bool)
        or not isinstance(simulations, Integral)
        or simulations <= 0
    ):
        raise MonteCarloError(
            "Initial value, horizon, and simulations must be positive."
        )
    if isinstance(seed, bool) or not isinstance(seed, Integral) or seed < 0:
        raise MonteCarloError("Seed must be a non-negative integer.")
    if horizon > _MAX_HORIZON or simulations > _MAX_SIMULATIONS:
        raise MonteCarloError(
            f"Horizon cannot exceed {_MAX_HORIZON} and simulations cannot exceed "
            f"{_MAX_SIMULATIONS}."
        )
    labels = (*asset_returns.columns, *weights.index)
    if any(not isinstance(label, str) or not label.strip() for label in labels):
        raise MonteCarloError("Asset labels must be non-empty strings.")
    return_labels = [label.strip().upper() for label in asset_returns.columns]
    weight_labels = [label.strip().upper() for label in weights.index]
    if (
        len(return_labels) != len(set(return_labels))
        or len(weight_labels) != len(set(weight_labels))
    ):
        raise MonteCarloError("Asset labels must be unique.")
    if set(weights.index) != set(asset_returns.columns):
        raise MonteCarloError("Weights must match the asset-return columns.")
    if (
        not pd.api.types.is_numeric_dtype(weights.dtype)
        or pd.api.types.is_bool_dtype(weights.dtype)
    ):
        raise MonteCarloError("Weights must contain numeric values.")
    if np.iscomplexobj(weights.to_numpy()):
        raise MonteCarloError("Weights must be real-valued.")
    normalized_weights = weights.reindex(asset_returns.columns).astype(float)
    if (
        not np.isfinite(normalized_weights).all()
        or (normalized_weights < 0).any()
        or not np.isclose(normalized_weights.sum(), 1.0)
    ):
        raise MonteCarloError("Weights must be non-negative and sum to one.")

    with np.errstate(over="ignore", invalid="ignore"):
        historical_mean = asset_returns.mean().to_numpy()
        historical_covariance = asset_returns.cov().to_numpy()
    if not (
        np.isfinite(historical_mean).all()
        and np.isfinite(historical_covariance).all()
    ):
        raise MonteCarloError("Historical return statistics must be finite.")

    generator = np.random.default_rng(seed)
    simulated_assets = generator.multivariate_normal(
        historical_mean,
        historical_covariance,
        size=(horizon, simulations),
        check_valid="ignore",
    )
    portfolio_returns = np.einsum(
        "hsa,a->hs", simulated_assets, normalized_weights.to_numpy()
    )
    portfolio_returns = np.maximum(portfolio_returns, -0.999999)
    with np.errstate(over="ignore", invalid="ignore"):
        values = initial_value * np.cumprod(1.0 + portfolio_returns, axis=0)
    if not np.isfinite(values).all():
        raise MonteCarloError("Simulated portfolio values must be finite.")
    values = np.vstack((np.full(simulations, initial_value), values))
    paths = pd.DataFrame(values, index=pd.RangeIndex(horizon + 1, name="Day"))
    ending_values = paths.iloc[-1].rename("Ending value")

    return MonteCarloResult(
        paths=paths,
        ending_values=ending_values,
        median_ending_value=float(ending_values.median()),
        mean_ending_value=float(ending_values.mean()),
        probability_below_start=float((ending_values < initial_value).mean()),
        percentile_5=float(ending_values.quantile(0.05)),
        percentile_95=float(ending_values.quantile(0.95)),
    )
