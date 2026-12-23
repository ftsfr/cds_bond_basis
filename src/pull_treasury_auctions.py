"""
Pull the list of Treasury auctions from TreasuryDirect.

It says when each note and bond was issued, which is what tells the newest issues from
older ones. See https://treasurydirect.gov/TA_WS/securities/jqsearch
"""

import json

import numpy as np
import pandas as pd
import requests

import chartbook

BASE_DIR = chartbook.env.get_project_root()
DATA_DIR = BASE_DIR / "_data"
FILENAME = "treasury_auctions.parquet"
URL = "https://treasurydirect.gov/TA_WS/securities/jqsearch?format=jsonp"
COLUMNS = ["cusip", "issueDate", "maturityDate", "type", "term"]
ISSUE_TERMS = np.array([2, 3, 4, 5, 7, 10, 15, 20, 30])


def nominal_term(df):
    """
    The term an issue is known by, e.g. "10-Year" for a 10-year note reopened after a month.

    TreasuryDirect no longer gives it. `securityTerm` is what is left at the auction, and
    `originalSecurityTerm` is the term when a reopened issue was first sold.
    """
    term = df["securityTerm"].astype(object)
    is_coupon = df["type"].isin(["Note", "Bond", "TIPS", "FRN"])
    whole = term.str.fullmatch(r"\d+-Year")
    original = df["originalSecurityTerm"].replace("", None).fillna(term)
    parts = original.str.extract(r"(?:(\d+)-Year)?\s*(?:(\d+)-Month)?").astype(float).fillna(0)
    years = (parts[0] + parts[1] / 12).to_numpy()
    nearest = ISSUE_TERMS[np.abs(years[:, None] - ISSUE_TERMS).argmin(axis=1)]
    rounded = pd.Series([f"{y}-Year" for y in nearest], index=df.index)
    return term.mask(is_coupon & ~whole, rounded)


def pull_treasury_auctions():
    """One row per auction, the reopenings of an issue included."""
    response = requests.get(URL, timeout=300)
    response.raise_for_status()
    text = response.text
    data = json.loads(text[text.index("(") + 1 : text.rindex(")")])
    df = pd.DataFrame(data["securityList"])
    df["term"] = nominal_term(df)
    df = df[COLUMNS]
    for col in ["issueDate", "maturityDate"]:
        df[col] = pd.to_datetime(df[col], errors="coerce")
    return df


if __name__ == "__main__":
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    df = pull_treasury_auctions()
    df.to_parquet(DATA_DIR / FILENAME, index=False)
    print(f">> Treasury auctions: {len(df):,}, to {df['issueDate'].max():%Y-%m-%d}")
