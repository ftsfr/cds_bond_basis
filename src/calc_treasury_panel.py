"""
Number the Treasury issues from newest to oldest and add the number to the CRSP quotes.

Gurkaynak, Sack, and Wright leave the newest issues out of the curve, because they often
trade at a premium. CRSP does not say which they are, so this uses the auction dates. The
method is the one of the pipeline ftsfr/crsp_treasury.
"""

import numpy as np
import pandas as pd

import chartbook
import pull_crsp_treasury
import pull_treasury_auctions

BASE_DIR = chartbook.env.get_project_root()
DATA_DIR = BASE_DIR / "_data"
FILENAME = "treasury_panel.parquet"


def number_issues(auctions, dates):
    """
    The place of each note and bond among the live issues of its type and term, by date.

    `run` is 0 for the newest issue, 1 for the one before it, and so on. An issue is live
    from its first issue date to its maturity.
    """
    issues = (
        auctions[auctions["type"].isin(["Note", "Bond"])]
        .sort_values(["maturityDate", "issueDate"])
        .groupby("cusip")
        .first()
        .reset_index()
    )
    result = []
    for _, group in issues.groupby(["type", "term"]):
        group = group.sort_values("issueDate", ascending=False)
        for date in dates:
            live = group.loc[(group["issueDate"] <= date) & (date <= group["maturityDate"]), "cusip"]
            result.append(pd.DataFrame({"caldt": date, "cusip": live.values, "run": np.arange(len(live))}))
    return pd.concat(result, ignore_index=True)


def add_run(quotes, auctions):
    """Add `run` to the quotes. It is -1, unknown, for an issue that is not in the auction data."""
    runs = number_issues(auctions, sorted(quotes["caldt"].unique()))
    runs["tcusip"] = runs["cusip"].str[:8]  # CRSP leaves out the check digit
    panel = quotes.merge(runs[["caldt", "tcusip", "run"]], on=["caldt", "tcusip"], how="left", validate="m:1")
    panel["run"] = panel["run"].fillna(-1).astype(int)
    return panel


if __name__ == "__main__":
    quotes = pd.read_parquet(DATA_DIR / pull_crsp_treasury.FILENAME)
    auctions = pd.read_parquet(DATA_DIR / pull_treasury_auctions.FILENAME)
    panel = add_run(quotes, auctions)
    panel.to_parquet(DATA_DIR / FILENAME, index=False)
    print(f">> Treasury panel: {len(panel):,} quotes, {(panel['run'] < 0).mean():.1%} with no auction")
