# CDS-Bond Basis

Monthly CDS-bond basis of US corporate bonds: the CDS spread at the bond's maturity minus the bond's own spread, from July 2002 to December 2023.

**Replication.** It follows the CDS-bond basis of Siriwardane, Sunderam and Wallen (2025) but is not an exact replication: from 2010 to February 2020, the correlation with the authors' series is 0.83 for High Yield and 0.61 for Investment Grade, and our level is lower (see the [replication notes](docs_src/replication_notes.md#check-against-the-paper)).

## What you get

| File in `_data/` | Content |
|---|---|
| `ftsfr_cds_bond_basis_aggregated.parquet` | Mean basis of Investment Grade and of High Yield bonds |
| `ftsfr_cds_bond_basis_non_aggregated.parquet` | Basis of each of 10,991 bonds; `unique_id` is the CUSIP |

Columns: `unique_id`, `ds` (last day of the month) and `y` (basis points).

## Quickstart

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and a WRDS account with Markit CDS, WRDS Bond Returns, CRSP and CRSP Treasury. Keep your WRDS password in `~/.pgpass`.

```bash
git clone https://github.com/ftsfr/cds_bond_basis.git
cd cds_bond_basis
cp .env.example .env
```

Set `WRDS_USERNAME` in `.env`, then pull the data and build everything:

```bash
uv run doit
```

The files are written to `_data/`, and a site with charts and documentation to `docs/index.html`.

The pull sends one Duo request. If the login fails, find the cause before you run it again: repeated requests can lock your account. After the pulls, the build takes about 8 minutes and 12 GB of memory.

### Check that your data match ours

To match the data used on the current version of the FTSFR website, run:

```bash
uv run chartbook lock --check
```

It compares your files with the hashes in `chartbook.lock`. They match if every line has a ✓: `exact match`, or
`rows match through <date>` if your pull has newer rows. A ✗ names the dates that differ, for example because the source
has revised its data.

## Before you use the data

- **Negative means that the bond is cheap relative to its CDS.** The trade is to buy the bond and CDS protection.
- **Our basis is more negative than published ones,** by 20 to 25 basis points on average from 2010 to 2016 and by more before 2010. Most of the gap since 2010 comes from the riskless curve: we use Treasuries, and the literature uses swaps.
- **Single distressed bonds can move the High Yield mean.** No value is trimmed. Use the bond file if you prefer medians or trimmed means.
- **Bonds that are unrated or rated CCC+ or lower are not included.**

## Method

```
basis = 10,000 × (CDS par spread - bond Z-spread)
```

1. Take senior unsecured, fixed-coupon bonds with 1 to 10 years to maturity.
2. Link each bond to the CDS of its issuer, and interpolate the CDS spread to the bond's maturity.
3. Solve for the Z-spread: the constant spread over the Treasury curve that reprices the bond.
4. Average by rating category, with at least 5 bonds a month.

## Data sources

- **WRDS:** Markit CDS, WRDS Bond Returns, CRSP and CRSP Treasury. These data are licensed, and so are the output files: do not redistribute them.
- **Public:** TreasuryDirect auctions and the Federal Reserve's yield curve

## References

- Siriwardane, E., A. Sunderam, and J. Wallen (2025). "Segmented Arbitrage." *Journal of Finance* 80(5), 2543-2590.
- Bai, J., and P. Collin-Dufresne (2019). "The CDS-Bond Basis."
- Duffie, D. (1999). "Credit Swap Valuation."

## More

- [Replication notes](docs_src/replication_notes.md): the method in detail, comparisons with the papers, and limits of the data
- [Changelog](CHANGELOG.md): changes to the data
