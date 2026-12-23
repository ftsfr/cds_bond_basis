"""The curve fit finds a known curve again. Made-up bonds, no licensed data."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from finm.fixedincome import discount, spot

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gsw2006_yield_curve import coupon_dates, fit_curve_for_quote_date, treasury_cashflows

DATE = pd.Timestamp("2015-06-30")
YEARS = np.array([1.0, 2, 5, 10, 20, 30])


def bonds(params):
    """Sixty bonds of 0.5 to 30 years, priced off the curve `params`."""
    months = np.arange(6, 366, 6)
    df = pd.DataFrame(
        {
            "caldt": DATE,
            "tmatdt": [DATE + pd.DateOffset(months=int(m), days=15) for m in months],
            "tcouprt": 2.0 + (np.arange(len(months)) % 5),
            "tdduratn": 300.0 * (months / 12) ** 0.8,
            "tcusip": [f"BOND{m:04d}" for m in months],
        }
    )
    flows = treasury_cashflows(df)
    df["price"] = (flows @ discount((flows.columns - DATE).days / 365.25, params)).to_numpy()
    return df


@pytest.mark.parametrize(
    "params",
    [
        (2.0, 12.0, 0.045, -0.02, -0.01, 0.03),
        (1.0, 6.0, 0.04, -0.038, -0.03, 0.02),  # rates near zero, as in 2009 to 2015
        (4.0, 0.7, 0.03, 0.02, 0.02, -0.03),  # inverted
    ],
)
def test_the_fit_finds_the_curve(params):
    fitted, error = fit_curve_for_quote_date(DATE, bonds(params))
    assert error < 1e-10
    assert np.abs(spot(YEARS, fitted) - spot(YEARS, params)).max() < 1e-6  # 0.01 bp


def test_one_wrong_price_does_not_stop_the_fit():
    params = (2.0, 12.0, 0.045, -0.02, -0.01, 0.03)
    df = bonds(params)
    df.loc[20, "price"] += 1.0
    fitted, _ = fit_curve_for_quote_date(DATE, df)
    assert np.abs(spot(YEARS, fitted) - spot(YEARS, params)).max() < 0.002


def test_a_bond_that_matures_at_a_month_end_pays_at_month_ends():
    """On Friday 30 August 2002 the coupon of Saturday 31 August was still to come."""
    dates = coupon_dates(pd.Timestamp("2002-08-30"), pd.Timestamp("2003-02-28"))
    assert dates == [pd.Timestamp("2002-08-31"), pd.Timestamp("2003-02-28")]
    dates = coupon_dates(pd.Timestamp("2003-01-31"), pd.Timestamp("2004-08-31"))
    assert [f"{d:%Y-%m-%d}" for d in dates] == ["2003-02-28", "2003-08-31", "2004-02-29", "2004-08-31"]
    dates = coupon_dates(pd.Timestamp("2003-01-31"), pd.Timestamp("2004-02-15"))
    assert [f"{d:%Y-%m-%d}" for d in dates] == ["2003-02-15", "2003-08-15", "2004-02-15"]
