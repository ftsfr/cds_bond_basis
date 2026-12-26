# Replication notes: CDS-bond basis

The method in detail, comparisons with the papers, and limits of the data. For how to get the data, see the [README](../README.md).

## Interpretation

- **Negative basis**: the bond is cheap relative to its CDS. An investor who can
  borrow at the riskless rate gains by buying the bond and buying CDS protection.
- **Positive basis**: the opposite trade, which needs a short position in the bond.
- **Investment Grade and High Yield** are equal-weighted means over bonds.

SSW describe the direction of the CDS trade in two ways. Section 3.1 of the
November 2021 draft has the investor sell CDS contracts when the basis is negative;
Appendix A.1.7 has the investor buy protection. The appendix is the one that
hedges the bond, and we follow it.

## Method

1. **Bonds** (`pull_wrds_bond_ret.py`). From WRDS Bond Returns: senior unsecured
   (`security_level = 'SEN'`), 1 to 10 years to maturity, more than USD 100,000
   outstanding, not convertible, month-end price of at least 50, fixed coupon
   (`ncoups > 0` and `coupon > 0`), and last trade (`t_date`) in the month of the row.
2. **CDS** (`pull_wrds_markit.py`). Markit par spreads on senior unsecured USD debt
   of US entities, at 1, 3, 5, 7 and 10 years. The restructuring clause is the market
   convention of the date: MR to April 8, 2009 and XR after (Bai and Collin-Dufresne,
   section 3.1). The pull ends in December 2023, so the basis does too.
3. **Link** (`merge_cds_bond.py`). Each bond gets the RED code that Markit lists for
   its ISIN. The obligation table holds only a few bonds per entity, so other bonds
   get the RED code of their issuer (first six characters of the CUSIP). If several
   codes compete, the one with the most CDS quotes wins. Where both routes give a
   code, they agree for 94% of bond-months. Known limit: a bond keeps one code for the
   whole sample, so if an issuer got a new code (a new name, for example), the months
   under the other code are lost. This costs about 25,000 bond-months, or 6%. Using the
   code quoted in each month would lower the means by 1 to 2 bps.
4. **Maturity match**. A cubic spline over the CDS tenors, on the last CDS date of the
   month, gives the par spread at the bond's maturity. Bonds outside the quoted
   tenors are dropped (tolerance 3 days), because the spline is not a forecast there.
5. **Z-spread** (`process_z_spread.py`). Solved from the full price (clean price plus
   accrued interest), searching from -20% to 200%.
6. **Basis** (`process_final_product.py`). Unrated bonds are dropped: WRDS files them
   under High Yield. Bonds rated CCC+ or lower in the month are dropped too, as in the
   authors' public data. No value is trimmed for its size. The monthly means need at
   least 5 bonds per rating category, which is our own rule.

## Departures from the paper

| Subject | Paper | Here | Effect |
|---|---|---|---|
| Riskless curve | Markit Z-spreads. Bai and Collin-Dufresne use the LIBOR swap curve | Treasury curve | Lowers the basis by about 15 bps on average from January 2010 to October 2016, and by more before the crisis |
| Bond prices | Markit composite quotes | Month-end TRACE prices of WRDS Bond Returns | More noise from month to month |
| Dates | Same day for bond and CDS | Last trade in the month against month-end CDS and curve | Using the trade date moves the mean by 0.4 bps (Investment Grade) and 0.6 bps (High Yield) |
| Putable bonds | Excluded | Not excluded: the bond table has no field for them | Not measured |
| Bonds rated CCC+ or lower | Not in the paper. The notes to the authors' public data exclude firms rated CCC or below | Excluded by the rating of the bond, not of the firm | Lowers High Yield by about 17 bps from January 2010 to February 2020 |

**How sure are we about the riskless curve?** For Bai and Collin-Dufresne it is
certain: they name the swap curve. Duffie (1999) also notes that the short Treasury
rate is not a pure default-free rate and prefers general collateral. SSW do not name
the curve behind Markit's Z-spread. The data point to swaps: the gap between the
authors' series and ours moves with the swap spread, and for Investment Grade it
nearly closes when we measure our spread over swaps (table below). For High Yield it
narrows from 26 to 11 bps. Changing the curve needs a swap-rate
source that this repo does not have.

## Check against the paper

Our series against the monthly ones that the authors published. All means are in basis
points.

| Sample | Rating | Ours | Authors | Correlation | Bonds per month |
|---|---|---|---|---|---|
| Jan 2010 to Feb 2020 | Investment Grade | -36.4 | -21.5 | 0.61 | 2,011 |
| | High Yield | -85.5 | -66.0 | 0.83 | 348 |
| Jan 2010 to Oct 2016 | Investment Grade | -43.7 | -24.1 | 0.56 | 1,942 |
| | High Yield | -93.4 | -68.1 | 0.76 | 362 |
| Same, over swaps (approximate) | Investment Grade | -28.7 | -24.1 | 0.81 | 1,873 |
| | High Yield | -79.1 | -68.1 | 0.83 | 356 |
| Jan 2003 to Dec 2009 | Investment Grade | -83.8 | -23.4 | 0.89 | 1,282 |
| | High Yield | -79.8 | -6.4 | 0.82 | 275 |

**Before 2010 our level is much lower than the authors'**, by about 60 to 75 bps, although the
two series move together. The Treasury curve explains part of this, because swap spreads were wider
then. We have not measured how much. The paper's sample starts in 2010.

The two rows over swaps, and the effects of single choices given elsewhere in this file, come from a
separate WRDS extract of the same tables, 2010 to 2024. On the months that both cover, the extract
and the present data differ by 0.8 bps (Investment Grade) and 2.1 bps (High Yield) on average.

**Why bonds rated CCC+ or lower are excluded.** The rule comes from the notes to the
authors' public data: "Firms rated CCC or below are excluded due to liquidity reasons."
There is also a reason in the data. Close to default, CDS trades for an upfront payment,
and a par spread above 100% a year is not a yearly gain that anyone earns. The bonds of
iHeartCommunications, after its credit event of December 2016, would have moved the High
Yield mean to +151 bps in that month and +171 bps in the next. The rule does not bring our
level closer to the authors': it lowers the High Yield mean to February 2020 by about 17 bps.
It does raise the correlation, from 0.61 to 0.83.

Single distressed bonds still matter. One bond of PHH Corporation has a basis of about
-5,400 bps in March 2020 and lowers the High Yield mean of that month by about 15 bps. No
source gives a rule to drop it.

"Over swaps" adds the swap spread at the bond's maturity, from the Federal Reserve's
H.15 swap rates, which end in October 2016. It is an approximation made for this
check, not an output of the pipeline.

## Data sources

- **WRDS Markit**: CDS par spreads (`markit.CDS2001` to `markit.CDS2023`), RED entities
  (`markit.redent`) and RED obligations (`markit_red.redobllookup`).
- **WRDS Bond Returns** (`wrdsapps_bondret.bondret`): bond prices, terms and ratings.
- **CRSP** (`crsp.stksecurityinfohdr`): company header, for the RED-CRSP link file.
- **CRSP Treasury** (`crspm.tfz_dly`, `crspm.tfz_iss`): daily quotes of notes and bonds, for the Treasury curve.
- **TreasuryDirect**: the list of auctions, which tells the newest Treasury issues from older ones. Public.
- **Federal Reserve**: the nominal yield curve (`feds200628.csv`), for dates when the fitted curve is implausible. Public.

The outputs derive from licensed WRDS and Markit data. They are restricted and must
not be redistributed.

## Papers

- **Siriwardane, Sunderam, and Wallen (2021)** - "Segmented Arbitrage"
  - Source of the definition, the bond filters and the averages by rating
- **Bai and Collin-Dufresne (2019)** - "The CDS-Bond Basis"
  - Source of the restructuring clause; measures the basis over the swap curve
- **Duffie (1999)** - "Credit Swap Valuation"
  - Why a CDS spread equals a bond spread over a riskless rate, and which rate

### Findings that appear in our data

- The basis is negative on average since 2010, and more so for High Yield than for
  Investment Grade
- It widens in periods of stress: in March 2020 the mean goes from -34 to -181 bps for
  Investment Grade and from -211 to -312 bps for High Yield. The widest months are
  November 2008 for Investment Grade (-307) and December 2008 for High Yield (-523)
