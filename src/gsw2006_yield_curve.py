"""
Nelson-Siegel-Svensson yield-curve fitting following Gurkaynak, Sack, and
Wright (2006). Adapted for ftsfr from the student replication of
Siriwardane, Sunderam, Wallen (2021).

This module only contains fitting code. The Treasury quotes come from
calc_treasury_panel.py.
"""

import sys
from pathlib import Path

sys.path.insert(1, "./src/")

import numpy as np
import pandas as pd
from scipy.optimize import least_squares

from finm.fixedincome import (
    spot,
    discount,
    gurkaynak_sack_wright_filters,
)

import chartbook

BASE_DIR = chartbook.env.get_project_root()
DATA_DIR = BASE_DIR / "_data"
CRSP_TREASURY_PATH = DATA_DIR / "treasury_panel.parquet"

PARAM_NAMES = ("tau1", "tau2", "beta1", "beta2", "beta3", "beta4")

# Decay parameters (tau1, tau2) in years: the values scanned, and the limits of the fit
TAU_GRID = np.geomspace(0.1, 30, 14)
TAU_LIMITS = (0.05, 31.0)


def load_crsp_treasury_for_fitting() -> pd.DataFrame:
    """Load the ftsfr CRSP Treasury panel and apply GSW filters."""
    df = pd.read_parquet(CRSP_TREASURY_PATH)
    # Nullable numbers (Float64) break the optimizer when it tries extreme parameters.
    numbers = df.select_dtypes("Float64").columns
    df = df.astype({col: "float64" for col in numbers})
    df = gurkaynak_sack_wright_filters(df)
    return df


def coupon_dates(quote_date, maturity_date):
    """
    Semiannual coupon dates after the quote date, counted back from maturity.

    A security that matures on the last day of a month pays on the last day of the month: one
    that matures on 28 February pays on 31 August. `finm.fixedincome.get_coupon_dates` says
    28 August, and so loses a coupon that a price of 30 August still contains.
    """
    dates, date = [], maturity_date
    while date > quote_date:
        dates.append(date)
        date = maturity_date - pd.DateOffset(months=6 * len(dates))
        if maturity_date.is_month_end:
            date += pd.offsets.MonthEnd(0)
    return dates[::-1]


def treasury_cashflows(df):
    """Payments per 100 of face value. One row per security, one column per payment date."""
    flows = [
        dict.fromkeys(coupon_dates(quote, maturity), coupon / 2)
        for quote, maturity, coupon in zip(df["caldt"], df["tmatdt"], df["tcouprt"])
    ]
    for flow, maturity in zip(flows, df["tmatdt"]):
        flow[maturity] += 100
    return pd.DataFrame(flows, index=df.index).fillna(0.0).sort_index(axis=1)


def _loadings(t, tau1, tau2):
    """The spot rate's derivative in the four betas, and its parts for tau1 and tau2."""
    e1, e2 = np.exp(-t / tau1), np.exp(-t / tau2)
    s1, s2 = (1 - e1) * tau1 / t, (1 - e2) * tau2 / t
    betas = np.column_stack([np.ones_like(t), s1, s1 - e1, s2 - e2])
    ds1 = (1 - e1) / t - e1 / tau1
    ds2 = (1 - e2) / t - e2 / tau2
    return betas, ds1, ds1 - e1 * t / tau1**2, ds2 - e2 * t / tau2**2


def _scan(residuals, jacobian):
    """Fit the betas for each pair of taus on the grid. Return the low points, best first."""
    n = len(TAU_GRID)
    errors, params = np.full((n, n), np.inf), {}
    for i, tau1 in enumerate(TAU_GRID):
        for j, tau2 in enumerate(TAU_GRID):
            x = np.array([tau1, tau2, 0.04, 0.0, 0.0, 0.0])
            for _ in range(3):  # Gauss-Newton steps: the problem is nearly linear in the betas
                step = np.linalg.lstsq(jacobian(x)[:, 2:], residuals(x), rcond=1e-10)[0]
                x[2:] -= step
            error = np.mean(residuals(x) ** 2)
            if np.isfinite(error):
                errors[i, j], params[i, j] = error, x
    lows = [
        (i, j)
        for i, j in params
        if errors[i, j] <= errors[max(i - 1, 0) : i + 2, max(j - 1, 0) : j + 2].min()
    ]
    best = sorted(params, key=errors.__getitem__)[:4]
    return [params[k] for k in sorted({*lows, *best}, key=errors.__getitem__)[:12]]


def fit_curve_for_quote_date(quote_date, df_all: pd.DataFrame):
    """
    Fit NSS parameters on a single quote date. Return the parameters and the error.

    The objective is that of Gurkaynak, Sack and Wright (2006), as in `finm.fixedincome.fit`:
    the mean squared price error, weighted by 1 / duration. That function's general minimizer
    stops before it reaches the minimum, at a point that depends on the versions of Python
    and SciPy. The objective also has several local minima. So the taus are scanned on a
    grid, and least squares with exact derivatives starts from the grid's low points.
    """
    quote_date = pd.Timestamp(quote_date)
    df = df_all[df_all["caldt"] == quote_date]
    cashflows = treasury_cashflows(df)
    t = ((cashflows.columns - quote_date).days / 365.25).to_numpy(float)
    cashflows = cashflows.to_numpy(float)
    prices = df["price"].to_numpy(float)
    weights = 1 / np.sqrt(df["tdduratn"].to_numpy(float))

    def residuals(x):
        return weights * (cashflows @ np.exp(-t * (_loadings(t, x[0], x[1])[0] @ x[2:])) - prices)

    def jacobian(x):
        betas, dtau1_b1, dtau1_b2, dtau2_b3 = _loadings(t, x[0], x[1])
        d_spot = np.column_stack([dtau1_b1 * x[3] + dtau1_b2 * x[4], dtau2_b3 * x[5], betas])
        d_discount = -(t * np.exp(-t * (betas @ x[2:])))[:, None] * d_spot
        return weights[:, None] * (cashflows @ d_discount)

    low, high = TAU_LIMITS
    fits = [
        least_squares(
            residuals,
            start,
            jac=jacobian,
            bounds=([low, low] + [-np.inf] * 4, [high, high] + [np.inf] * 4),
            x_scale="jac",
            xtol=1e-12,
            ftol=1e-12,
            gtol=1e-12,
            max_nfev=500,
        )
        for start in _scan(residuals, jacobian)
    ]
    if not fits:
        raise RuntimeError(f"No curve could be fitted on {quote_date.date()}")
    best = min(fits, key=lambda f: f.cost)
    return best.x, np.mean(best.fun**2)


def _resolve_quote_date(target_date, available_dates: pd.DatetimeIndex):
    """
    Map a target date to an available CRSP quote date.

    Priority:
    1) exact date
    2) latest prior date in the same month
    """
    target_date = pd.Timestamp(target_date)
    if target_date in available_dates:
        return target_date, "exact"

    prior = available_dates[available_dates <= target_date]
    if len(prior) == 0:
        return pd.NaT, "no_prior_date"

    candidate = prior[-1]
    if candidate.to_period("M") == target_date.to_period("M"):
        return candidate, "prior_same_month"
    return pd.NaT, "no_date_in_month"
