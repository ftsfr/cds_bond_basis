"""
Pull daily quotes of Treasury notes and bonds from CRSP, to fit the Treasury curve.

The query is the one of the pipeline ftsfr/crsp_treasury, with fewer columns and a
later start: the bond data of this pipeline begin in July 2002.
"""

from datetime import datetime

import pandas as pd

import chartbook

BASE_DIR = chartbook.env.get_project_root()
DATA_DIR = BASE_DIR / "_data"
FILENAME = "crsp_treasury_quotes.parquet"
START_DATE = "2002-01-01"


def get_treasury_quotes(db, start_date=START_DATE, end_date=None):
    """Daily quotes of notes and bonds. `db` is an open WRDS connection."""
    end_date = end_date or datetime.today().strftime("%Y-%m-%d")
    query = f"""
    SELECT
        tfz.kytreasno, tfz.kycrspid, iss.tcusip,
        tfz.caldt,
        iss.tmatdt,
        iss.tfcaldt, -- First call date, empty if not callable
        tfz.tdbid, tfz.tdask, tfz.tdaccint,
        tfz.tdduratn,
        iss.tcouprt,
        iss.itype, -- 1 noncallable bond, 2 noncallable note
        ROUND((iss.tmatdt - iss.tdatdt) / 365.0) AS original_maturity
    FROM
        crspm.tfz_dly AS tfz
    LEFT JOIN
        crspm.tfz_iss AS iss
    ON
        tfz.kytreasno = iss.kytreasno AND
        tfz.kycrspid = iss.kycrspid
    WHERE
        tfz.caldt BETWEEN '{start_date}' AND '{end_date}' AND
        iss.itype IN (1, 2)
    """
    return add_derived_columns(db.raw_sql(query, date_cols=["caldt", "tmatdt", "tfcaldt"]))


def add_derived_columns(df):
    """Add days to maturity, whether the bond is callable, and the price with accrued interest."""
    df = df.copy()
    df["days_to_maturity"] = (df["tmatdt"] - df["caldt"]).dt.days
    df["callable"] = pd.to_datetime(df["tfcaldt"]).fillna(pd.Timestamp(0)) != pd.Timestamp(0)
    df["price"] = (df["tdbid"] + df["tdask"]) / 2.0 + df["tdaccint"].fillna(0)
    return df.reset_index(drop=True)


def main(db):
    df = get_treasury_quotes(db)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(DATA_DIR / FILENAME, index=False)
    print(f">> CRSP Treasury quotes: {len(df):,} rows, to {df['caldt'].max():%Y-%m-%d}", flush=True)
