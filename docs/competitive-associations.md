## Competitive card associations

The competitive API exposes format-specific mainboard card co-occurrence. For a selected card, MERX measures:

- **Support**: percentage of imported mainboard decklists containing both cards.
- **Confidence**: percentage of decklists containing the selected card that also contain the partner.
- **Lift**: observed pair frequency divided by the frequency expected if the two cards were independent in the same format/window.
- **Top-cut share**: percentage of shared decklists that reached the event's recorded top cut.

These are descriptive associations, not proof that one card causes another to be played or that the pair is a functional combo. Archetype structure can create high co-occurrence. Results are scoped to the selected format and time window, use only imported public decklists, and show sample counts so thin samples are visible. The denominator is mainboard decklists, not every tournament entrant.

TopDeck-derived associations require linked TopDeck attribution wherever shown and remain subject to the restrictions in competitive-data-policy.md.
