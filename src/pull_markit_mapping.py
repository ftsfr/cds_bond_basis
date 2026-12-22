"""
This script pulls a table that maps RED codes from the Markit CDS database to
ISIN codes in the Mergent Bond database.
Code adjusted by Alex Wang
"""

import sys
from pathlib import Path

sys.path.insert(1, "./src/")

import chartbook

BASE_DIR = chartbook.env.get_project_root()
DATA_DIR = BASE_DIR / "_data"


def get_mapping(db):
    """
    Fetch the ISIN and RED code of senior unsecured obligations from the Markit
    table `markit_red.redobllookup`. `db` is an open WRDS connection.
    """
    table_name = "markit_red.redobllookup"
    query = f"""
    SELECT
        redcode, -- REDCODE (Markit Primary Entity ID)
        ticker, -- 	Markit Entity Ticker
        obl_cusip, -- Obligation CUSIP.
        isin, -- The International Securities Identification Number associated with this issue.
        tier

    FROM
        {table_name} AS a
    WHERE
        (a.tier = 'SNRFOR')
    """
    return db.raw_sql(query)


def main(db):
    combined_df = get_mapping(db)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    combined_df.to_parquet(DATA_DIR / "RED_and_ISIN_mapping.parquet")
