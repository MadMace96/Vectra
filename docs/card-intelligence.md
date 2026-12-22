# Card gameplay and printing intelligence

MERX stores two linked levels of Scryfall data:

- **Oracle profile**: card identity, mana cost/value, type line, Oracle text, colors/color identity, keywords, produced mana, format legalities, and reserved-list flag. Multiple printings share one Oracle profile.
- **Printing profile**: exact Scryfall printing ID, set, collector number, rarity, release date, finishes, reprint/promo/digital flags, language, and frame effects.

The bounded Scryfall market-universe refresh and daily tracked-printing collection sync upsert this metadata from the same card objects they already retrieve. This covers both market candidates and user-tracked printings without an additional per-card API request, and keeps gameplay metadata separate from price history. Price signals continue to use the dedicated market-price pipeline, not Scryfall bulk prices.

## Mechanical role hints

The first classifier is deterministic and explainable. It searches Oracle text and card types for patterns such as mana production, card draw, tutors, removal, sweepers, counterspells, graveyard recursion, tokens, protection, discard, extra turns, and card-type synergies.

Every profile records a classifier version (oracle-text-rules-v1). These are **role hints**, not a full Magic rules engine, deck-fit score, synergy proof, or prediction. Future classifier changes must be versioned and evaluated rather than silently rewriting what the model means.

## Format legality

Legalities are stored as Scryfall's current snapshot. They answer whether a card is currently legal in a format; they do not indicate demand, tournament adoption, or whether the card is competitively strong. Historical analyses must use timestamped snapshots rather than today's legality retroactively.

## Supply caveats

Printing date, rarity, reprint flag, finish availability, and reserved-list status are descriptive supply context. They are not a count of copies in circulation, inventory depth, or active listings. MERX must not infer exact scarcity from these fields alone.

## Next layers

- Build format-specific card co-occurrence and lift from imported decklists.
- Link verified combo relationships from approved sources where terms permit.
- Add role-aware feature tests to the walk-forward predictor only after measuring incremental value against price-only and momentum baselines.
