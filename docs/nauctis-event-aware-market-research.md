# Nauctis: The Sunken Realm event-aware market research plan

## Why this is needed

The current Spec Dashboard is returning generic near-term trend candidates (for example, low-priced ordinary printings with modest 30-day estimates). Those can be valid signals, but they do not answer the separate, higher-impact question: which existing cards may gain demand from the next set, and which existing printings may lose value because a reprint is coming?

Nauctis: The Sunken Realm releases February 5, 2027; prerelease begins January 29, 2027. Wizards has described an underwater setting and four Commander products. The official WPN product announcement says each booster display includes one of 20 Sunken Treasures box toppers, comprising 15 artifact reprints and five new-to-Magic artifacts. These facts create two different prospective signal families: theme/commander demand and known reprint supply risk.

## Required separate dashboard lanes

Do not blend event research leads into the calibrated 7/30/90-day forecast rankings. Display them as clearly labelled early research leads until their predictive value is demonstrated.

### 1. Event beneficiaries (upside research)

Find existing accessible printings that could benefit from confirmed set mechanics, creature types, tribes, commanders, and deck strategies.

For Nauctis, research themes include:
- Merfolk and tap/convoke/creature-wide strategies (Merfolk Regiment).
- Sea monsters, graveyard filling, discard, mill, and reanimation (Terrors of the Abyss).
- Sharks, combat, Blood tokens, and discard (Blood in the Water).
- Group hug, table politics, resource-sharing, and Treasures (Seal the Deal).
- Revealed mechanics and card text from official previews as they become available.

Mechanic matching must use actual Oracle text and Commander color identity. Rank evidence by specificity: exact named interaction / direct enabler first, tribal or mechanic synergy next, broad flavor/theme last. Do not treat flavor-only matches as strong synergy.

### 2. Reprint exposure (downside research)

Build a printing-level reprint-risk lane, not a card-name-only warning.

For each confirmed reprint:
- Resolve the exact Oracle identity and every affected existing printing.
- Record first-seen announcement timestamp and source URL.
- Estimate new supply exposure by product type and distribution (main set, box topper, Commander deck, promo, premium-only).
- Separate accessible ordinary copies from scarce collector treatments. A reprint in a premium treatment does not automatically make every existing treatment equivalent.
- Track pre-announcement price, announcement-to-release movement, and post-release movement.
- Distinguish confirmed reprints from rumors, leaks, and speculative reprint candidates.

The 15 confirmed Sunken Treasures artifact reprints are direct downside research leads for existing accessible printings, but do not assume every reprint must fall: demand, new treatment preference, and supply distribution can offset the effect.

### Reaver Cleaver worked example

The December 2026 leaked Seal the Deal precon list includes The Reaver Cleaver, and contemporaneous coverage cited an approximately $20–$21 cheapest-nonfoil price. This is an ideal test case for the reprint-risk lane, but the individual deck inclusion must remain labelled **leaked/unconfirmed** until an official source confirms it.

Expected Vectra behavior:
- Create a downside research lead as soon as the leak is first observed, with its source and timestamp; do not call it an officially confirmed reprint.
- Resolve The Reaver Cleaver's Oracle identity, then enumerate its existing printings and finishes separately. Do not collapse all treatments into one card-name price.
- Preserve the cheapest accessible nonfoil price as the ordinary-play baseline, while separately tracking premium/collector versions.
- Estimate exposure from the standard Commander deck and the separate Premium Edition foil product; do not assume their print runs or distribution are equal or known.
- Model downside scenarios using historical precon reprints with comparable starting price, scarcity, deck inclusion, and product distribution. Label scenario ranges as estimates, not certain targets.
- Track the card at announcement, preorder, prerelease, release, and post-release 7/30/90-day milestones.
- Record whether the market priced in the leak before official confirmation. Avoid treating the leak date and official confirmation date as interchangeable.

Regression expectation: a leaked decklist can create a timestamped, lower-evidence downside lead; only official confirmation can upgrade its evidence status. The system must not invent a known supply quantity or a guaranteed price decline.

### 3. Set-cycle event calendar

Store official dates and event phases: first announcement, preview/story start, spoiler season, full decklist reveal, preorder, prerelease, tabletop release, and post-release supply absorption. Re-score research leads as information arrives. Do not use future event information in forecasts timestamped before it became public.

## Evidence and ranking

Every event lead must show:
- affected card and exact printing(s);
- event / commander / mechanic / reprint link;
- evidence category (official confirmed, official preview, third-party report, leak/unconfirmed, mechanical inference);
- first-seen timestamp and source;
- why the interaction or supply change matters;
- accessible-price baseline, recent trend, price freshness, liquidity availability, and reprint/printing caveats;
- confidence in the evidence match, explicitly not a probability of price increase/decrease.

Confirmed reprints should rank separately from inferred reprint risk. Unconfirmed leaks must never be presented as facts or blended with official evidence.

## Prospective evaluation

Archive every event lead before its market outcome is known. Measure exact-printing returns at 7, 30, and 90 days from first-seen time and from relevant event milestones. Compare:
- direct synergy candidates vs broad-theme candidates vs matched non-candidates;
- confirmed reprints vs comparable non-reprinted printings;
- event-aware ranking vs existing price-only and momentum ranking;
- ordinary playable printings vs premium collector treatments.

Use chronological walk-forward evaluation. Features and sources must have first-seen timestamps no later than the prediction timestamp. Report upside and downside separately, sample sizes and missing outcomes. Do not adjust forecast weights until event leads show repeatable incremental out-of-sample lift.

## Regression tests

Add tests ensuring:
- an announced reprint only affects forecasts after its first-seen timestamp;
- a leak is labelled unconfirmed and cannot be promoted to confirmed reprint;
- exact Oracle identity is used to resolve reprints while each printing/finish remains distinct;
- premium-only reprints do not automatically classify all ordinary printings as premium collector items;
- Commander color identity is respected;
- generic flavor overlap scores below direct rules-text synergy;
- event leads remain separate from calibrated forecast picks;
- repeated ingestion of the same event is idempotent;
- event calendar milestones cannot leak into earlier forecast snapshots;
- the Reaver Cleaver leaked-precon example produces a timestamped unconfirmed downside lead, not a confirmed reprint or guaranteed price target.

## Release safety

This is a research/discovery lane first. Do not force 15 candidates when evidence is insufficient. Do not change price forecast weights or weaken eligibility gates based on a single upcoming set. Development branch only; no merge, deployment, or production-data mutation without explicit approval.
