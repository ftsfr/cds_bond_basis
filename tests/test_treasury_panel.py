"""The newest Treasury issues are found from the auction dates. Made-up issues, no licensed data."""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from calc_treasury_panel import add_run, number_issues
from pull_crsp_treasury import add_derived_columns
from pull_treasury_auctions import nominal_term

AUCTIONS = pd.DataFrame(
    [
        ("AAAAAAAA1", "2020-01-15", "2022-01-15", "Note", "2-Year"),
        ("BBBBBBBB2", "2020-02-15", "2022-02-15", "Note", "2-Year"),
        ("BBBBBBBB2", "2020-03-15", "2022-02-15", "Note", "2-Year"),  # a reopening
        ("CCCCCCCC3", "2020-01-15", "2030-01-15", "Note", "10-Year"),
        ("DDDDDDDD4", "2020-01-15", "2020-02-15", "Bill", "4-Week"),
    ],
    columns=["cusip", "issueDate", "maturityDate", "type", "term"],
).astype({"issueDate": "datetime64[ns]", "maturityDate": "datetime64[ns]"})


def runs_on(date):
    return number_issues(AUCTIONS, [pd.Timestamp(date)]).set_index("cusip")["run"].to_dict()


def test_newest_issue_of_each_term_is_zero():
    assert runs_on("2020-02-01") == {"AAAAAAAA1": 0, "CCCCCCCC3": 0}
    assert runs_on("2020-02-20") == {"BBBBBBBB2": 0, "AAAAAAAA1": 1, "CCCCCCCC3": 0}


def test_a_reopening_does_not_make_an_issue_newer_or_count_twice():
    assert runs_on("2020-03-20") == runs_on("2020-02-20")


def test_a_matured_issue_leaves():
    assert "AAAAAAAA1" not in runs_on("2022-01-20")


def test_an_issue_without_an_auction_is_unknown_not_newest():
    date = pd.Timestamp("2020-02-20")
    quotes = pd.DataFrame({"caldt": date, "tcusip": ["BBBBBBBB", "ZZZZZZZZ"]})
    assert add_run(quotes, AUCTIONS)["run"].tolist() == [0, -1]


def test_price_has_accrued_interest_and_an_empty_call_date_is_not_callable():
    quotes = pd.DataFrame(
        {
            "caldt": pd.Timestamp("2020-02-20"),
            "tmatdt": pd.Timestamp("2020-03-01"),
            "tfcaldt": [pd.NaT, pd.Timestamp("2025-01-01")],
            "tdbid": 99.0,
            "tdask": 101.0,
            "tdaccint": [0.5, None],
        }
    )
    df = add_derived_columns(quotes)
    assert df["price"].tolist() == [100.5, 100.0]
    assert df["callable"].tolist() == [False, True]
    assert df["days_to_maturity"].tolist() == [10, 10]


def test_a_reopened_issue_keeps_its_first_term():
    df = pd.DataFrame(
        [
            ("Note", "9-Year 11-Month", "10-Year"),
            ("Note", "2-Year", "5-Year"),  # sold as a new 2-year note, with an old CUSIP
            ("Bond", "30-Year", ""),
        ],
        columns=["type", "securityTerm", "originalSecurityTerm"],
    )
    assert nominal_term(df).tolist() == ["10-Year", "2-Year", "30-Year"]
