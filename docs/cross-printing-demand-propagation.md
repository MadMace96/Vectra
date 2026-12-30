# Cross-printing demand propagation

## Purpose

Separate ordinary player-market copies from materially more expensive versions of the same Oracle card, then detect cases where demand for the accessible base copy is accelerating before a premium printing follows.

## Printing classification

- Compare exact printing/finish variants grouped by Oracle identity; a single Scryfall printing may contribute separate normal, foil, and etched price series.
- Use the cheapest credible normal/nonfoil printing as the accessible base reference when one is available.
- Classify each printing independently.
- A foil, etched, showcase, borderless, promo, or full-art flag alone does not automatically make a printing premium.
- A material price gap requires both an absolute and relative difference. The current heuristic uses a $10 absolute gap and 2.5x relative multiple, with a second guard for versions priced at least $10 when the gap is at least $8 and the multiple is at least 3x. These are tunable materiality guards, not a universal $100 card-price cutoff.
- Explicit serialized or separately verified scarce-collectible status remains premium regardless of the observed price gap.
- If no base peer is available, the system reports insufficient comparison coverage rather than inferring a premium classification from finish alone.

## Cross-printing demand propagation

A premium printing can enter the separate `cross_printing_lagging` discovery lane when:
- the accessible base printing has positive, accelerating momentum (at least 8% over 7 days or 15% over 30 days);
- the premium printing has not followed (under 15% 7-day movement and at least a 5 percentage-point lag);
- both price series meet the current price-quality floor; and
- neither series has a flagged price-spike anomaly.

The lane is a research lead, not a price forecast, probability, or buy signal. It does not change adaptive forecast weights. Future validation must compare matured premium-printing outcomes against price-only and momentum baselines.

## Coverage and leakage safeguards

The market API supplements its rotating analysis window with finish-specific price history for all known active market-scope printings sharing the Oracle identities in that window. This is broader than the current forecast window, but it is not a complete Scryfall catalog: undiscovered or untracked printings cannot be compared. The response records the comparison scope and base-printing reference. Only observations available as of the current evaluation date are used; later prices are never used as input features.
