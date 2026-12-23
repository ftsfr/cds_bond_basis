"""
Z-spread processing for the CDS-bond basis pipeline.

For each (date, bond), solve for the constant continuous-compounded spread z
that reprices observed bond cash flows off the fitted NSS Treasury curve:

    Price_obs = sum_i CF_i * DF_tsy(t_i; theta) * exp(-z * t_i)

It stands in for FR_{i,t,tau}, the floating-rate spread of Siriwardane, Sunderam,
Wallen (2021). They take the Z-spread that Markit computes. Ours is over
Treasuries, while the literature measures the bond spread over the LIBOR swap
curve, so our spread is higher and our basis lower; see the README.
The CDS-bond basis is then par_spread - z_spread.
"""

import sys
from pathlib import Path

sys.path.insert(1, "./src/")

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from finm.fixedincome import discount, spot

import gsw2006_yield_curve as yc
import chartbook

BASE_DIR = chartbook.env.get_project_root()
DATA_DIR = BASE_DIR / "_data"
# Use the "_all" variant which preserves NSS parameters (BETA0..3, TAU1, TAU2)
# needed to back out a Fed-fitted Treasury curve when the CRSP NSS fit is
# pathological (e.g., produces 25% spot rates on certain dates).
FED_CURVE_PATH = DATA_DIR / "fed_yield_curve_all.parquet"


# Range in which the Z-spread is searched. The upper end of 200% is above the
# spread of any bond that costs at least 50 and has a year or more to run, so
# that distressed bonds are solved. If there is no root, the row has no spread.
Z_LOWER = -0.20
Z_UPPER = 2.00


def _to_timestamp(x):
    return pd.Timestamp(x)


def normalize_day_count_basis(day_count_basis):
    """Normalize day-count strings; default to 30/360."""
    if day_count_basis is None or pd.isna(day_count_basis):
        return "30/360"
    dcb = str(day_count_basis).strip().upper()
    if dcb in {"", "NAN", "NONE"}:
        return "30/360"
    if "ACT" in dcb and "360" in dcb:
        return "ACT/360"
    if "ACT" in dcb and "ACT" in dcb:
        return "ACT/ACT"
    if "30" in dcb and "360" in dcb:
        return "30/360"
    return "30/360"


def year_fraction(start_date, end_date, day_count_basis="30/360"):
    """Year fraction under 30/360, ACT/ACT, or ACT/360 conventions."""
    start = _to_timestamp(start_date)
    end = _to_timestamp(end_date)
    if end <= start:
        return 0.0

    dcb = normalize_day_count_basis(day_count_basis)
    if dcb == "ACT/360":
        return (end - start).days / 360.0
    if dcb == "ACT/ACT":
        return (end - start).days / 365.25

    y1, m1, d1 = start.year, start.month, min(start.day, 30)
    y2, m2, d2 = end.year, end.month, end.day
    if d2 == 31 and d1 == 30:
        d2 = 30
    return (360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)) / 360.0


def _build_coupon_schedule_from_next_coupon(
    quote_date, maturity_date, next_coupon_date, coupon_frequency=2
):
    """
    Build forward coupon dates from next coupon to maturity.

    A coupon due on the quote date itself is included, because the accrued interest of that
    day still contains it. A coupon date in the last days before maturity (30 December for a
    bond that matures on 31 December) is the coupon paid at maturity, not one more.
    """
    if next_coupon_date is None or pd.isna(next_coupon_date):
        return None

    quote_date = _to_timestamp(quote_date)
    maturity_date = _to_timestamp(maturity_date)
    next_coupon_date = _to_timestamp(next_coupon_date)

    if next_coupon_date < quote_date:
        return None
    if next_coupon_date > maturity_date:
        return None

    months = int(round(12 / coupon_frequency))
    last = maturity_date - pd.Timedelta(days=5)
    dates = []
    d = next_coupon_date
    while d < last:
        dates.append(d)
        d = next_coupon_date + pd.DateOffset(months=months * len(dates))
    dates.append(maturity_date)
    return pd.DatetimeIndex(dates)


def build_bond_cashflows(
    quote_date,
    maturity_date,
    coupon_rate,
    day_count_basis="30/360",
    next_coupon_date=None,
    principal=100.0,
    coupon_frequency=2,
    coupon_is_percent=True,
):
    """Build coupon + principal cash flows for a fixed-rate bond."""
    quote_date = _to_timestamp(quote_date)
    maturity_date = _to_timestamp(maturity_date)
    if maturity_date <= quote_date:
        return np.array([], dtype=float), np.array([], dtype=float)

    cpn = float(coupon_rate)
    if coupon_is_percent:
        cpn = cpn / 100.0

    coupon_dates = None
    if next_coupon_date is not None and not pd.isna(next_coupon_date):
        coupon_dates = _build_coupon_schedule_from_next_coupon(
            quote_date=quote_date,
            maturity_date=maturity_date,
            next_coupon_date=next_coupon_date,
            coupon_frequency=coupon_frequency,
        )

    if coupon_dates is None or len(coupon_dates) == 0:
        times = np.array(
            [year_fraction(quote_date, maturity_date, day_count_basis=day_count_basis)],
            dtype=float,
        )
        cfs = np.array([principal], dtype=float)
        return times, cfs

    payment_dates = pd.DatetimeIndex(coupon_dates).sort_values()
    times = np.array(
        [
            year_fraction(quote_date, d, day_count_basis=day_count_basis)
            for d in payment_dates
        ],
        dtype=float,
    )
    times = np.maximum(times, 1e-6)  # the curve is not defined at zero, for a coupon due today

    cpn_cf = principal * cpn / coupon_frequency
    cfs = np.full(shape=len(times), fill_value=cpn_cf, dtype=float)
    if len(payment_dates) > 1:
        # The last period can be a short one, which pays interest for its own length only.
        share = coupon_frequency * year_fraction(payment_dates[-2], maturity_date, day_count_basis)
        if share < 0.95:
            cfs[-1] *= share
    cfs[-1] += principal
    return times, cfs


def price_from_curve_and_zspread(times, cash_flows, nss_params, z_spread):
    """Price from NSS curve + constant z-spread (continuous compounding)."""
    if len(times) == 0:
        return np.nan

    base_df = discount(times, params=np.asarray(nss_params, dtype=float))
    spread_df = np.exp(-float(z_spread) * np.asarray(times, dtype=float))
    return float(
        np.dot(np.asarray(cash_flows, dtype=float), base_df * spread_df)
    )


def calculate_z_spread(
    quote_date,
    maturity_date,
    coupon_rate,
    observed_price,
    nss_params,
    day_count_basis="30/360",
    next_coupon_date=None,
    principal=100.0,
    coupon_frequency=2,
    coupon_is_percent=True,
    price_is_clean=False,
    accrued_interest=None,
    z_lower=Z_LOWER,
    z_upper=Z_UPPER,
):
    """Solve for z-spread that matches the observed bond price."""
    obs_price = float(observed_price)
    nss_params = np.asarray(nss_params, dtype=float)
    ai_used = np.nan
    if price_is_clean:
        if accrued_interest is None or pd.isna(accrued_interest):
            ai_used = 0.0
            clean_price_status = "clean_price_ai_assumed_zero"
        else:
            ai_used = float(accrued_interest)
            clean_price_status = "clean_price_ai_input"
        obs_price = obs_price + ai_used
    else:
        clean_price_status = "dirty_price_input"

    times, cash_flows = build_bond_cashflows(
        quote_date=quote_date,
        maturity_date=maturity_date,
        coupon_rate=coupon_rate,
        day_count_basis=day_count_basis,
        next_coupon_date=next_coupon_date,
        principal=principal,
        coupon_frequency=coupon_frequency,
        coupon_is_percent=coupon_is_percent,
    )
    if len(times) == 0:
        return {
            "z_spread": np.nan,
            "z_spread_bps": np.nan,
            "model_price": np.nan,
            "status": "failed: no_cashflows",
            "accrued_interest_used": ai_used,
            "price_input_status": clean_price_status,
        }

    def objective(z):
        model_price = price_from_curve_and_zspread(
            times, cash_flows, nss_params, z
        )
        return model_price - obs_price

    f_lo = objective(z_lower)
    f_hi = objective(z_upper)

    if np.isnan(f_lo) or np.isnan(f_hi):
        return {
            "z_spread": np.nan,
            "z_spread_bps": np.nan,
            "model_price": np.nan,
            "status": "failed: invalid_objective",
            "accrued_interest_used": ai_used,
            "price_input_status": clean_price_status,
        }

    if f_lo * f_hi > 0:
        return {
            "z_spread": np.nan,
            "z_spread_bps": np.nan,
            "model_price": np.nan,
            "status": "failed: root_not_bracketed",
            "accrued_interest_used": ai_used,
            "price_input_status": clean_price_status,
        }

    z_star = brentq(objective, z_lower, z_upper, maxiter=200, xtol=1e-10)
    model_price = price_from_curve_and_zspread(
        times, cash_flows, nss_params, z_star
    )

    return {
        "z_spread": float(z_star),
        "z_spread_bps": float(z_star * 1e4),
        "model_price": float(model_price),
        "status": "ok",
        "accrued_interest_used": ai_used,
        "price_input_status": clean_price_status,
    }


def get_nss_params_for_date(
    quote_date,
    df_treasury: pd.DataFrame | None = None,
    fed_curve_df: pd.DataFrame | None = None,
    fed_fallback_tolerance_pct_pts: float = 0.5,
):
    """
    Return NSS parameters for the requested date.

    Resolves the target date to the latest prior CRSP quote date in the same
    month if no exact match exists. If a Fed GSW table with NSS columns is
    available and the CRSP-based fit looks pathological, fall back to the Fed
    parameters for that date.
    """
    qd = _to_timestamp(quote_date)

    if df_treasury is None:
        df_treasury = yc.load_crsp_treasury_for_fitting()

    caldt = pd.to_datetime(df_treasury["caldt"])
    available_dates = pd.DatetimeIndex(
        caldt.dropna().drop_duplicates().sort_values()
    )
    resolved_date, date_match = yc._resolve_quote_date(qd, available_dates)
    if pd.isna(resolved_date):
        raise ValueError(
            f"No Treasury quote date available for target date {qd.date()} "
            f"(date_match={date_match})."
        )

    params_star, _ = yc.fit_curve_for_quote_date(resolved_date, df_treasury)
    params_crsp = np.asarray(params_star, dtype=float)

    if fed_curve_df is None:
        if FED_CURVE_PATH.exists():
            fed_curve_df = pd.read_parquet(FED_CURVE_PATH)
        else:
            fed_curve_df = None

    if fed_curve_df is None:
        return params_crsp

    fed_df = fed_curve_df.copy()
    fed_df.index = pd.to_datetime(fed_df.index)
    fed_dates = pd.DatetimeIndex(
        fed_df.index.dropna().drop_duplicates().sort_values()
    )
    fed_date_used, _ = yc._resolve_quote_date(qd, fed_dates)
    if pd.isna(fed_date_used):
        return params_crsp

    fed_row = fed_df.loc[pd.Timestamp(fed_date_used)]
    required_fed_cols = {
        "SVENY01",
        "SVENY05",
        "SVENY10",
        "BETA0",
        "BETA1",
        "BETA2",
        "BETA3",
        "TAU1",
        "TAU2",
    }
    if not required_fed_cols.issubset(set(fed_row.index)):
        return params_crsp

    crsp_spots_pct = np.array(
        [
            float(spot([1.0], params_crsp)[0] * 100),
            float(spot([5.0], params_crsp)[0] * 100),
            float(spot([10.0], params_crsp)[0] * 100),
        ],
        dtype=float,
    )
    fed_spots_pct = np.array(
        [
            float(fed_row["SVENY01"]),
            float(fed_row["SVENY05"]),
            float(fed_row["SVENY10"]),
        ],
        dtype=float,
    )
    abs_diff = np.abs(crsp_spots_pct - fed_spots_pct)
    if np.any(abs_diff > float(fed_fallback_tolerance_pct_pts)):
        params_fed = np.array(
            [
                float(fed_row["TAU1"]),
                float(fed_row["TAU2"]),
                float(fed_row["BETA0"]) / 100.0,
                float(fed_row["BETA1"]) / 100.0,
                float(fed_row["BETA2"]) / 100.0,
                float(fed_row["BETA3"]) / 100.0,
            ],
            dtype=float,
        )
        return params_fed

    return params_crsp
