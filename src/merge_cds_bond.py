"""
Merge WRDS bond returns + RED-code mapping + Markit CDS spreads.

Each bond gets one RED code: that of its ISIN when the Markit obligation table
lists it, otherwise that of its issuer (first six characters of the CUSIP). The
CDS par spreads of the RED code are then interpolated onto the bond's
time-to-maturity with a cubic spline per (redcode, date).
"""

import sys
import warnings
from pathlib import Path

sys.path.insert(1, "./src/")

import numpy as np
import pandas as pd
from scipy.interpolate import CubicSpline

from process_z_spread import year_fraction
import chartbook

BASE_DIR = chartbook.env.get_project_root()
DATA_DIR = BASE_DIR / "_data"
BOND_RED_CODE_FILE_NAME = "wrds_bondret_project.parquet"
CDS_FILE_NAME = "markit_cds.parquet"
FINAL_ANALYSIS_FILE_NAME = "Final_data.parquet"
RED_CODE_FILE_NAME = "RED_and_ISIN_mapping.parquet"
RED_MERGED_FILE_NAME = "Red_Data.parquet"
RED_ENTITY_FILE_NAME = "markit_red_crsp_link.parquet"

# A bond with one year left can come out a day or two short of 365 days under
# 30/360. Beyond this tolerance the CDS curve would be extrapolated.
TENOR_TOLERANCE_DAYS = 3


def _compute_mat_days_from_zspread_convention(df: pd.DataFrame) -> pd.Series:
    """Time-to-maturity in 365-day units using the same convention as process_z_spread."""
    has_day_count = "day_count_basis" in df.columns

    def _one_row(row):
        d = row["date"]
        m = row["maturity"]
        if pd.isna(d) or pd.isna(m):
            return np.nan
        dcb = row["day_count_basis"] if has_day_count else "30/360"
        return 365.0 * year_fraction(d, m, day_count_basis=dcb)

    return df.apply(_one_row, axis=1)


def cusip_from_isin(isin: pd.Series) -> pd.Series:
    """
    Nine-character CUSIP inside an ISIN (characters 3 to 11).

    Only ISINs with the prefix US or CA contain a CUSIP; others give a missing value.
    """
    isin = isin.astype(str).str.strip().str.upper()
    return isin.str[2:11].where(isin.str[:2].isin(["US", "CA"]))


def _clean_codes(s: pd.Series) -> pd.Series:
    """Upper-case codes, with empty and missing values as NaN."""
    s = s.astype("object").where(s.notna()).str.strip().str.upper()
    return s.mask(s.isin(["", "NAN", "NONE"]))


def _one_red_per_key(map_df: pd.DataFrame, key: str, cds_counts: pd.Series):
    """Keep one RED code per key: the one with most CDS quotes, then the first in order."""
    out = map_df[[key, "redcode"]].dropna().drop_duplicates()
    out = out.assign(n_quotes=out["redcode"].map(cds_counts).fillna(0))
    out = out.sort_values([key, "n_quotes", "redcode"], ascending=[True, False, True])
    return out.drop_duplicates(subset=[key], keep="first")[[key, "redcode"]]


def merge_red_code_into_bond_treas(bond_treas_df, red_c_df, cds_df, red_entity_df=None):
    """
    Give each bond of the WRDS bondret panel one RED code.

    1. The RED code that Markit lists for the bond's ISIN (red_c_df).
    2. For bonds not listed there, the RED code of the issuer: the first six
       characters of the CUSIP, matched to those of the listed obligations and
       to entity_cusip in red_entity_df.

    The obligation table lists a few reference obligations per entity, not every
    bond, so step 1 alone finds about a quarter of the bonds. If an ISIN or an
    issuer maps to several RED codes, the one with most Markit CDS quotes is
    kept (tie-break: RED code ascending). Column red_link says which step
    matched, "isin" or "issuer". Bonds without a RED code are dropped.
    """
    if "isin" not in bond_treas_df.columns:
        raise ValueError("bond_treas_df must include an 'isin' column.")
    if "isin" not in red_c_df.columns or "redcode" not in red_c_df.columns:
        raise ValueError("red_c_df must include 'isin' and 'redcode' columns.")

    cds_counts = _clean_codes(cds_df["redcode"]).value_counts()

    by_isin = pd.DataFrame(
        {"isin": _clean_codes(red_c_df["isin"]), "redcode": _clean_codes(red_c_df["redcode"])}
    )
    by_issuer = pd.DataFrame(
        {"issuer_cusip": cusip_from_isin(by_isin["isin"]).str[:6], "redcode": by_isin["redcode"]}
    )
    if red_entity_df is not None:
        entities = pd.DataFrame(
            {
                "issuer_cusip": _clean_codes(red_entity_df["entity_cusip"]),
                "redcode": _clean_codes(red_entity_df["redcode"]),
            }
        )
        by_issuer = pd.concat([by_issuer, entities], ignore_index=True)

    isin_to_red = _one_red_per_key(by_isin, "isin", cds_counts)
    issuer_to_red = _one_red_per_key(by_issuer, "issuer_cusip", cds_counts)

    bond_df = bond_treas_df.copy()
    bond_df["isin"] = _clean_codes(bond_df["isin"])
    bond_df = bond_df.dropna(subset=["isin"])
    issuer_cusip = cusip_from_isin(bond_df["isin"]).str[:6]
    red_isin = bond_df["isin"].map(isin_to_red.set_index("isin")["redcode"])
    red_issuer = issuer_cusip.map(issuer_to_red.set_index("issuer_cusip")["redcode"])
    bond_df["redcode"] = red_isin.fillna(red_issuer)
    bond_df["red_link"] = np.where(red_isin.notna(), "isin", "issuer")
    merged_df = bond_df.dropna(subset=["redcode"]).copy()

    if {"date", "maturity"}.issubset(merged_df.columns):
        merged_df["date"] = pd.to_datetime(merged_df["date"], errors="coerce")
        merged_df["maturity"] = pd.to_datetime(merged_df["maturity"], errors="coerce")
        merged_df["mat_days"] = _compute_mat_days_from_zspread_convention(merged_df)

    return merged_df.reset_index(drop=True)


def merge_cds_into_bonds(bond_red_df, cds_df):
    """
    Merge CDS par spreads into bond data via per-(redcode, date) cubic spline
    interpolation on tenor. Aligns each bond observation to the latest prior
    CDS quote date in the same month.

    Bonds whose maturity is outside the tenors quoted for their RED code on that
    date are dropped: a cubic spline is not a forecast of the curve beyond them.
    """
    required_bond_cols = {"date", "redcode", "mat_days"}
    missing_bond = sorted(required_bond_cols.difference(bond_red_df.columns))
    if missing_bond:
        raise ValueError(f"bond_red_df is missing required columns: {missing_bond}")

    bond_df = bond_red_df.copy()
    cds_work = cds_df.copy()

    required_cds_cols = {"date", "redcode", "tenor", "parspread"}
    missing_cds = sorted(required_cds_cols.difference(cds_work.columns))
    if missing_cds:
        raise ValueError(f"cds_df is missing required columns: {missing_cds}")

    bond_df["date"] = pd.to_datetime(bond_df["date"], errors="coerce").dt.normalize()
    bond_df["redcode"] = bond_df["redcode"].astype(str).str.strip().str.upper()
    bond_df["mat_days"] = pd.to_numeric(bond_df["mat_days"], errors="coerce")
    bond_df = bond_df.dropna(subset=["date", "redcode", "mat_days"])

    cds_work["date"] = pd.to_datetime(cds_work["date"], errors="coerce").dt.normalize()
    cds_work["redcode"] = cds_work["redcode"].astype(str).str.strip().str.upper()
    cds_work["tenor"] = cds_work["tenor"].astype(str).str.strip().str.upper()
    cds_work["parspread"] = pd.to_numeric(cds_work["parspread"], errors="coerce")

    cds_work = cds_work.dropna(subset=["date", "parspread", "tenor", "redcode"])

    cds_available_dates = pd.DatetimeIndex(
        pd.to_datetime(cds_work["date"]).dropna().drop_duplicates().sort_values()
    )
    if cds_available_dates.empty:
        warnings.warn("No usable CDS dates available after input cleaning.")
        out = bond_df.iloc[0:0].copy()
        out["par_spread"] = np.nan
        return out

    def _resolve_cds_date(target_date):
        d = pd.Timestamp(target_date)
        if d in cds_available_dates:
            return d
        prior = cds_available_dates[cds_available_dates <= d]
        if len(prior) == 0:
            return pd.NaT
        candidate = prior[-1]
        if candidate.to_period("M") == d.to_period("M"):
            return candidate
        return pd.NaT

    date_map = {d: _resolve_cds_date(d) for d in bond_df["date"].dropna().unique()}
    bond_df["cds_date"] = bond_df["date"].map(date_map)
    dropped_no_cds_date = int(bond_df["cds_date"].isna().sum())
    if dropped_no_cds_date > 0:
        warnings.warn(
            f"{dropped_no_cds_date} bond rows have no prior same-month CDS date; "
            "dropping."
        )
    bond_df = bond_df.dropna(subset=["cds_date"]).copy()

    if bond_df.empty:
        warnings.warn("No bond rows remain after CDS date alignment.")
        out = bond_df.iloc[0:0].copy()
        if "cds_date" in out.columns:
            out = out.drop(columns=["cds_date"])
        out["par_spread"] = np.nan
        return out

    cds_date_set = set(bond_df["cds_date"].unique())
    cds_work = cds_work[cds_work["date"].isin(cds_date_set)].copy()

    # One quote per tenor: the median over what is left, such as the 2003 and 2014
    # ISDA definitions of the same restructuring clause.
    c_df_avg = cds_work.groupby(["redcode", "date", "tenor"], as_index=False).agg(
        {"parspread": "median"}
    )

    df_unique_count = (
        c_df_avg.groupby(["redcode", "date"])["tenor"].nunique().reset_index()
    )
    df_unique_count.rename(columns={"tenor": "unique_tenor_count"}, inplace=True)
    df_unique_count = df_unique_count[df_unique_count["unique_tenor_count"] > 1]

    filtered_cds_df = c_df_avg.merge(
        df_unique_count[["redcode", "date"]], on=["redcode", "date"], how="inner"
    )

    if filtered_cds_df.empty:
        warnings.warn(
            "No (redcode, date) groups with at least two CDS tenors; "
            "returning empty CDS-bond merge output."
        )
        out = bond_df.iloc[0:0].copy()
        if "cds_date" in out.columns:
            out = out.drop(columns=["cds_date"])
        out["par_spread"] = np.nan
        return out

    tenor_to_days = {
        "1Y": 365,
        "3Y": 3 * 365,
        "5Y": 5 * 365,
        "7Y": 7 * 365,
        "10Y": 10 * 365,
    }

    filtered_cds_df["tenor_days"] = filtered_cds_df["tenor"].map(tenor_to_days)

    cubic_splines = {}
    WARN = False
    for (redcode, date), group in filtered_cds_df.groupby(["redcode", "date"]):
        x = group["tenor_days"].values
        y = group["parspread"].values
        sorted_indices = np.argsort(x)
        x_sorted, y_sorted = x[sorted_indices], y[sorted_indices]
        try:
            cubic_splines[(redcode, date)] = CubicSpline(x_sorted, y_sorted)
        except Exception:
            WARN = True

    if WARN:
        warnings.warn("Failed to fit cubic spline for some (redcode, date) pairs")

    red_set = set(filtered_cds_df["redcode"].unique())
    bond_df = bond_df[bond_df["redcode"].isin(red_set)]

    def add_par_spread_vectorized(df):
        df = df.copy()
        if df.empty:
            df["par_spread"] = np.nan
            return df

        mask = df.set_index(["redcode", "cds_date"]).index.isin(cubic_splines.keys())
        valid_rows = df.loc[mask]
        df.loc[mask, "par_spread"] = valid_rows.apply(
            lambda row: cubic_splines[(row["redcode"], row["cds_date"])](
                row["mat_days"]
            ),
            axis=1,
        )
        df["par_spread"] = df["par_spread"].fillna(np.nan)
        return df

    par_df = add_par_spread_vectorized(bond_df)
    par_df = par_df.dropna(subset=["par_spread"])

    quoted = filtered_cds_df.groupby(["redcode", "date"])["tenor_days"].agg(["min", "max"])
    quoted = quoted.reindex(pd.MultiIndex.from_frame(par_df[["redcode", "cds_date"]]))
    inside = (
        par_df["mat_days"].to_numpy() >= quoted["min"].to_numpy() - TENOR_TOLERANCE_DAYS
    ) & (par_df["mat_days"].to_numpy() <= quoted["max"].to_numpy() + TENOR_TOLERANCE_DAYS)
    print(f"Dropped {(~inside).sum()} bond rows with a maturity outside the quoted tenors.")
    par_df = par_df[inside]
    if "cds_date" in par_df.columns:
        par_df = par_df.drop(columns=["cds_date"])

    def safe_convert(x):
        if isinstance(x, list):
            return tuple(x)
        elif isinstance(x, np.ndarray):
            return tuple(x.tolist()) if x.ndim > 0 else x.item()
        else:
            return x

    par_df = par_df.map(safe_convert)
    par_df = par_df.drop_duplicates()

    return par_df


def main():
    print("Loading data...")
    corp_bonds_data = pd.read_parquet(DATA_DIR / BOND_RED_CODE_FILE_NAME)
    red_data = pd.read_parquet(DATA_DIR / RED_CODE_FILE_NAME)
    cds_data = pd.read_parquet(
        DATA_DIR / CDS_FILE_NAME, columns=["date", "redcode", "tenor", "parspread"]
    )
    red_entities = pd.read_parquet(
        DATA_DIR / RED_ENTITY_FILE_NAME, columns=["redcode", "entity_cusip"]
    )

    print("Merging RED codes into bond data...")
    corp_red_data = merge_red_code_into_bond_treas(
        corp_bonds_data, red_data, cds_data, red_entities
    )
    print(corp_red_data["red_link"].value_counts().to_string())
    print("Interpolating CDS spreads onto bond maturities...")
    final_data = merge_cds_into_bonds(corp_red_data, cds_data)

    print("Saving processed data...")
    corp_red_path = DATA_DIR / RED_MERGED_FILE_NAME
    final_path = DATA_DIR / FINAL_ANALYSIS_FILE_NAME
    corp_red_data.to_parquet(corp_red_path)
    final_data.to_parquet(final_path)

    print(f"Saved RED-merged bond data: {corp_red_path} ({len(corp_red_data)} rows)")
    print(f"Saved final CDS-bond merged data: {final_path} ({len(final_data)} rows)")


if __name__ == "__main__":
    main()
