"""
Pull the nominal yield curve of the Federal Reserve, with its Svensson parameters.

The curve is the one that Gurkaynak, Sack, and Wright (2007) estimate. The Z-spread step
uses it on dates when the curve fitted to the CRSP quotes is implausible.
"""

from io import StringIO

import pandas as pd
import requests

import chartbook

BASE_DIR = chartbook.env.get_project_root()
DATA_DIR = BASE_DIR / "_data"
FILENAME = "fed_yield_curve_all.parquet"
URL = "https://www.federalreserve.gov/data/yield-curve-tables/feds200628.csv"


def pull_fed_yield_curve():
    """Every column of the file, one row per day."""
    response = requests.get(URL, timeout=300)
    response.raise_for_status()
    return pd.read_csv(StringIO(response.text), skiprows=9, index_col=0, parse_dates=True)


if __name__ == "__main__":
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    df = pull_fed_yield_curve()
    df.to_parquet(DATA_DIR / FILENAME)
    print(f">> Fed yield curve: {len(df):,} days, to {df.index.max():%Y-%m-%d}")
