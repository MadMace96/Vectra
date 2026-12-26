# Commander synergy discovery

## Purpose

Identify older, inexpensive cards whose mechanical role becomes newly relevant
when a Commander is released. The discovery engine runs from exact Oracle text,
card types and Commander color identity. It produces explainable candidate
relationships; it does not claim to be a comprehensive Magic rules engine.

## Model contract

- Extract Commander mechanics (graveyard, discard, type changes, land types,
  counters, artifacts, tokens, sacrifice, spell casting, ETB/blink, landfall,
  life gain, energy, and token subtypes).
- Extract candidate roles (enablers, payoffs, recursion, type-matters cards,
  token doublers, proliferate, blink, and similar functions).
- Require the candidate's color identity to be a subset of the Commander's.
- Preserve each mechanic-to-role match as evidence and return a transparent
  0–100 discovery rank with a heuristic confidence label.
- Treat shared creature subtypes as a modest bonus, not as proof of synergy.
- Keep this rank separate from adoption, supply and price evidence.

## Forecast integration guardrail

Commander synergy is a catalyst/discovery feature, not a numeric price forecast.
It may nominate an early watch candidate before price momentum appears. It must
not alter the adaptive price-forecast ensemble until prospective, timestamped
walk-forward tests show incremental value beyond price-only, momentum and
adoption baselines.

## Next evidence layers

1. Join discovery candidates to exact Scryfall printings and the cheapest
   credible NM nonfoil accessible printing.
2. Add same-printing 7/30/90-day history and printing-level reprint context.
3. Measure Commander deck inclusion in comparable, timestamped cohorts and
   independent deck builders.
4. Measure completed sales/listing depth when a permitted provider supports it;
   never substitute price observations for transactions.
5. Evaluate whether synergy scores predict future adoption and price changes,
   using as-of timestamps to prevent leakage.

## Current coverage limitation

The scorer is deterministic and provider-neutral. The market API now compares
up to 100 recently released Commander profiles with older, ordinary, nonfoil
printings in the current rotating market-analysis window. It returns a separate
Commander-synergy opportunity group, limited to $0.50–$20 candidates with no
obvious late-stage positive repricing. Candidates matching multiple new
Commanders receive a small cross-Commander utility bonus.

This is a real market-API discovery lane, but its current universe is still the
rotating tracked market window—not every Scryfall Oracle card. It does not yet
maintain a complete Scryfall bulk-catalog index or collect all decklists. A
complete-market run requires a separately managed Scryfall bulk-catalog index
and evidence adapters. Do not expand PostgreSQL ingestion blindly; use the
existing object-storage/archive strategy and storage safeguards.
