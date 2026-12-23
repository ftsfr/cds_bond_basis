"""Checks of the CDS-bond basis on synthetic bonds. No licensed data is needed."""

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
# The pull script reads this name when it is imported. No test connects to WRDS.
os.environ.setdefault("WRDS_USERNAME", "unused")

from create_ftsfr_datasets import _stack_to_long  # noqa: E402
from merge_cds_bond import (  # noqa: E402
    cusip_from_isin,
    merge_cds_into_bonds,
    merge_red_code_into_bond_treas,
)
from process_final_product import (  # noqa: E402
    output_cb_final_products,
    process_cb_spread,
)
from process_z_spread import (  # noqa: E402
    build_bond_cashflows,
    calculate_z_spread,
    price_from_curve_and_zspread,
)
from pull_wrds_bond_ret import clean_bondret_for_cds_basis  # noqa: E402

MONTH_END = pd.Timestamp("2015-06-30")
# tau1, tau2, beta0..beta3: a curve that rises from about 1% to 3%
NSS_PARAMS = np.array([1.5, 10.0, 0.03, -0.02, 0.0, 0.0])

LISTED, UNLISTED, OTHER = "US111111AA11", "US111111BB28", "US999999ZZ90"


def cds_panel(redcode="RED001", level=0.01, tenors=("1Y", "3Y", "5Y", "7Y", "10Y")):
    """A flat CDS curve on one date."""
    return pd.DataFrame(
        {"date": MONTH_END, "redcode": redcode, "tenor": list(tenors), "parspread": level}
    )


def red_bond(redcode="RED001", years=5):
    return pd.DataFrame(
        {"isin": [LISTED], "date": [MONTH_END], "redcode": [redcode], "mat_days": [365.0 * years]}
    )


def bondret(**changes):
    """One row of WRDS Bond Returns, traded on the last day of the month."""
    row = {
        "date": MONTH_END,
        "issue_id": 1.0,
        "isin": LISTED,
        "principal_amt": 1000.0,
        "maturity": pd.Timestamp("2020-06-15"),
        "coupon": 5.0,
        "ncoups": 2.0,
        "price_eom": 100.0,
        "t_date": MONTH_END,
        "rating_num": 8.0,
        "rating_class": "0.IG",
    }
    return pd.DataFrame([{**row, **changes}])


# --- Bond to RED link -------------------------------------------------------


def link(red_map, cds, entities=None):
    bonds = pd.DataFrame({"isin": [LISTED, UNLISTED, OTHER]})
    out = merge_red_code_into_bond_treas(bonds, red_map, cds, entities)
    assert not out["isin"].duplicated().any()
    return out.set_index("isin")


def test_listed_isin_then_issuer_then_dropped():
    red_map = pd.DataFrame({"isin": [LISTED], "redcode": ["RED001"]})
    out = link(red_map, cds_panel())
    assert out["redcode"].to_dict() == {LISTED: "RED001", UNLISTED: "RED001"}
    assert out["red_link"].to_dict() == {LISTED: "isin", UNLISTED: "issuer"}


def test_isin_match_wins_over_the_issuer_with_more_quotes():
    red_map = pd.DataFrame({"isin": [LISTED, "US111111CC35"], "redcode": ["RED001", "RED002"]})
    cds = pd.concat([cds_panel("RED001"), cds_panel("RED002"), cds_panel("RED002")])
    out = link(red_map, cds)
    assert out.loc[LISTED, "redcode"] == "RED001"
    assert out.loc[UNLISTED, "redcode"] == "RED002"


def test_ties_go_to_the_red_code_with_most_quotes_then_first_in_order():
    red_map = pd.DataFrame({"isin": [LISTED] * 2, "redcode": ["RED001", "RED002"]})
    more_quotes = pd.concat([cds_panel("RED001"), cds_panel("RED002"), cds_panel("RED002")])
    assert (link(red_map, more_quotes)["redcode"] == "RED002").all()
    same_quotes = pd.concat([cds_panel("RED002"), cds_panel("RED001")])
    assert (link(red_map, same_quotes)["redcode"] == "RED001").all()


def test_issuer_is_also_found_in_the_entity_table():
    red_map = pd.DataFrame({"isin": [LISTED], "redcode": ["RED001"]})
    entities = pd.DataFrame({"entity_cusip": ["999999", None], "redcode": ["RED009", "RED010"]})
    assert link(red_map, cds_panel(), entities).loc[OTHER, "redcode"] == "RED009"


def test_cusip_from_isin():
    isin = pd.Series([LISTED, "CA2222222223", "XS0123456789", None])
    assert cusip_from_isin(isin).fillna("").tolist() == ["111111AA1", "222222222", "", ""]


# --- Bond filters -----------------------------------------------------------


def test_fixed_coupon_bond_traded_in_the_month_is_kept():
    assert len(clean_bondret_for_cds_basis(bondret())) == 1
    assert len(clean_bondret_for_cds_basis(bondret(t_date=pd.Timestamp("2015-06-01")))) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"t_date": pd.Timestamp("2015-05-29")},
        {"t_date": pd.Timestamp("2014-06-30")},
        {"t_date": pd.NaT},
        {"ncoups": 0.0},
        {"coupon": 0.0},
    ],
)
def test_stale_price_and_zero_coupon_are_dropped(changes):
    assert clean_bondret_for_cds_basis(bondret(**changes)).empty


# --- CDS curve --------------------------------------------------------------


def test_cds_spread_is_interpolated_at_the_bond_maturity():
    cds = cds_panel()
    cds["parspread"] = [0.001, 0.003, 0.005, 0.007, 0.010]
    out = merge_cds_into_bonds(red_bond(years=4), cds)
    assert float(out["par_spread"].iloc[0]) == pytest.approx(0.004, abs=1e-4)


def test_bond_outside_the_quoted_tenors_is_dropped():
    short_curve = cds_panel(tenors=("1Y", "3Y", "5Y"))
    assert len(merge_cds_into_bonds(red_bond(years=5), short_curve)) == 1
    assert merge_cds_into_bonds(red_bond(years=7), short_curve).empty


def test_cds_quote_is_never_later_than_the_bond_date():
    before = cds_panel(level=0.01).assign(date=MONTH_END - pd.Timedelta(days=2))
    after = cds_panel(level=0.02).assign(date=MONTH_END + pd.Timedelta(days=1))
    out = merge_cds_into_bonds(red_bond(), pd.concat([before, after]))
    assert float(out["par_spread"].iloc[0]) == pytest.approx(0.01)
    assert merge_cds_into_bonds(red_bond(), after).empty


def test_two_quotes_of_one_tenor_give_their_median():
    cds = pd.concat([cds_panel(level=0.01), cds_panel(level=0.02)])
    cds["docclause"] = ["XR"] * 5 + ["XR14"] * 5
    out = merge_cds_into_bonds(red_bond(), cds)
    assert float(out["par_spread"].iloc[0]) == pytest.approx(0.015)


# --- Z-spread ---------------------------------------------------------------


@pytest.mark.parametrize("z_true", [-0.01, 0.0, 0.015, 0.25, 0.60])
def test_z_spread_round_trip(z_true):
    """The solver returns the spread at which the bond was priced, also if distressed."""
    bond = dict(
        quote_date=MONTH_END,
        maturity_date=pd.Timestamp("2017-11-15"),
        coupon_rate=6.0,
        next_coupon_date=pd.Timestamp("2015-11-15"),
    )
    dirty = price_from_curve_and_zspread(*build_bond_cashflows(**bond), NSS_PARAMS, z_true)
    accrued = 0.75
    out = calculate_z_spread(
        **bond,
        observed_price=dirty - accrued,
        nss_params=NSS_PARAMS,
        price_is_clean=True,
        accrued_interest=accrued,
    )
    assert out["status"] == "ok"
    assert out["z_spread"] == pytest.approx(z_true, abs=1e-8)


# --- Basis, ratings and published ids ---------------------------------------


def basis_input(**changes):
    row = {
        "isin": LISTED,
        "date": MONTH_END,
        "par_spread": 0.010,
        "z_spread": 0.014,
        "rating_class": "0.IG",
        "rating_num": 8.0,
    }
    return pd.DataFrame([{**row, **changes}])


def test_sign_and_units():
    """A bond that is cheap against its CDS has a negative basis, in basis points."""
    out = process_cb_spread(basis_input())
    assert out["cds_basis_spread_bps"].iloc[0] == pytest.approx(-40.0)


def test_unrated_bond_is_not_high_yield():
    rated = basis_input(rating_class="1.HY", rating_num=13.0)
    unrated = basis_input(rating_class="1.HY", rating_num=np.nan)
    assert process_cb_spread(rated)["c_rating"].tolist() == ["High Yield"]
    assert process_cb_spread(unrated).empty


@pytest.mark.parametrize("rating_num, kept", [(16.0, 1), (17.0, 0), (22.0, 0)])
def test_bond_rated_ccc_plus_or_lower_is_dropped(rating_num, kept):
    out = process_cb_spread(basis_input(rating_class="1.HY", rating_num=rating_num))
    assert len(out) == kept


def test_large_basis_is_kept_and_failed_fit_is_dropped():
    assert len(process_cb_spread(basis_input(z_spread=0.30))) == 1
    assert process_cb_spread(basis_input(z_spread=np.nan)).empty


def test_aggregate_is_an_equal_weighted_mean():
    panel = pd.concat([basis_input(z_spread=0.010 + 0.001 * i) for i in range(5)])
    agg, _ = output_cb_final_products(process_cb_spread(panel))
    assert agg["cds_basis_spread_bps"].tolist() == pytest.approx([-20.0])
    assert agg["n_bonds"].tolist() == [5]


def test_published_id_is_the_nine_character_cusip():
    _, bonds = output_cb_final_products(process_cb_spread(basis_input()))
    out = _stack_to_long(
        bonds.assign(cusip=cusip_from_isin(bonds["isin"])), "cusip", "cds_basis_spread_bps"
    )
    assert list(out.columns) == ["unique_id", "ds", "y"]
    assert out["unique_id"].tolist() == ["111111AA1"]


def test_treasury_panel_with_nullable_numbers_is_converted(tmp_path, monkeypatch):
    import gsw2006_yield_curve as yc

    panel = pd.DataFrame({"price": pd.array([100.0, 101.0], dtype="Float64")})
    panel.to_parquet(tmp_path / "panel.parquet")
    monkeypatch.setattr(yc, "CRSP_TREASURY_PATH", tmp_path / "panel.parquet")
    monkeypatch.setattr(yc, "gurkaynak_sack_wright_filters", lambda df: df)
    assert yc.load_crsp_treasury_for_fitting()["price"].dtype == "float64"


def cash_flows(quote, maturity, next_coupon):
    return build_bond_cashflows(
        pd.Timestamp(quote), pd.Timestamp(maturity), 6.0, next_coupon_date=pd.Timestamp(next_coupon)
    )


def test_a_coupon_just_before_maturity_is_not_counted_twice():
    """Coupons on 30 June and 31 December: the last one is paid with the principal."""
    _, flows = cash_flows("2010-05-31", "2011-12-31", "2010-06-30")
    np.testing.assert_allclose(flows, [3, 3, 3, 103])


def test_a_short_last_period_pays_for_its_own_length():
    """Last regular coupon on 1 March, maturity on 1 May: two months of interest."""
    _, flows = cash_flows("2018-02-28", "2019-05-01", "2018-03-01")
    np.testing.assert_allclose(flows, [3, 3, 3, 101])


def test_a_coupon_due_on_the_quote_date_is_in_the_price():
    times, flows = cash_flows("2003-02-28", "2004-08-28", "2003-02-28")
    np.testing.assert_allclose(flows, [3, 3, 3, 103])
    assert 0 < times[0] < 1e-3
    assert np.isfinite(price_from_curve_and_zspread(times, flows, NSS_PARAMS, 0.01))
