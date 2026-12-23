"""
Pull everything this pipeline needs from WRDS, over a single login.

The four pull modules hold the queries. They are run here together because each
WRDS login sends a Duo request. The small tables come first, and each file is
written as soon as its table has arrived.
"""

import sys

sys.path.insert(1, "./src/")

import chartbook

import pull_crsp_treasury
import pull_markit_mapping
import pull_wrds_bond_ret
import pull_wrds_markit
from wrds_once import connection


def main():
    db = connection(chartbook.env.get("WRDS_USERNAME"))
    pull_markit_mapping.main(db)
    pull_wrds_markit.pull_link(db)
    pull_wrds_bond_ret.main(db)
    pull_crsp_treasury.main(db)
    pull_wrds_markit.pull_cds(db)


if __name__ == "__main__":
    main()
