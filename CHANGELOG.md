# Changelog

## December 2026

Data files built before December 23, 2026 should be replaced. Those of early 2026 hold an implied
riskless rate in percent (bond yield minus CDS spread), not a basis in basis points.
The data were rebuilt from a WRDS pull of that date: July 2002 to December 2023, 524,576 bond-months of 10,991 bonds.

Effects are for 2010 to 2023, with the bonds of the separate extract and the CDS file
that this repo had (all clauses mixed). Those for 2008-09 are estimates: they use an
older, partial extract, in which we reconstructed the coupon dates.

- **Few bonds were matched.** Only bonds whose own ISIN is in Markit's obligation
  table had a CDS spread. With the issuer link the sample grows from 112,172 to
  about 384,000 bond-months, after all the filters above.
- **Unsuitable prices were used.** Zero-coupon paper (mostly structured notes) was
  priced as fixed-rate bonds, and prices were carried forward from trades in earlier
  months, sometimes years old.
- **Unrated bonds counted as High Yield**, and bonds rated CCC+ or lower were included.
- **All restructuring clauses were mixed** in one median spread. This raised CDS spreads
  by about 1.5 bps on average since 2010.
- **A cut at 1,000 bps removed genuine values.** Neither paper has one. It also hid
  the crisis: without it, the High Yield mean of December 2008 goes from about -405 to
  about -450 bps. What it was meant to remove, CDS curves extrapolated beyond their
  last tenor, is now removed directly.
- **The Z-spread search stopped at 20%**, so distressed bonds were lost.

Two more were found on December 23, 2026, in the first rebuilt data. Together they move the monthly
means by about 1.3 bps on average, and by at most 8:

- **Coupon dates at month ends.** Treasury notes that mature on 28 February pay on 31 August, but
  their coupons were dated 28 August. When the last trading day of a month came before the 31st, a
  coupon was lost and the curve was wrong for that month. Corporate bonds that mature on the 31st
  could get one coupon too many, and so could bonds with a short last period. Bonds with a coupon due on the
  quote date were priced without any coupons. About 1,200 bond-months change by more than 100 bps.
- **The curve fit stopped early**, at a point that depended on the versions of Python and SciPy.
  The fit now reaches the minimum, and the data are the same in every environment we tried.

Together, apart from the clause and the two later corrections, these take the mean basis from -39 to -31 bps for
Investment Grade and from -79 to about -78 bps for High Yield. The High Yield mean hardly
moves because the effects offset each other.

With the rating rule in place, removing the cut changes Investment Grade by 0.2 bps in an
average month (at most 5) and High Yield by about 2 bps (at most 104, in March 2020). In
2008-09 it changes High Yield by about 13 bps in an average month. A few distressed bonds
can still move a monthly High Yield mean: use the bond-level file if you prefer medians or
trimmed means.
