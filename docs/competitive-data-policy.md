# Competitive data-source policy

## TopDeck.gg

MERX's optional TopDeck adapter uses the documented Tournament API only. It requests completed tournament results and public decklists; it does not use staff-only views, player contact details, Discord identifiers, or private event data.

The adapter intentionally stores tournament facts and deck composition only. Player names and provider player IDs are ignored. Deck records are keyed from event, public deck contents, and result fields.

TopDeck's current Developer Terms (effective October 27, 2026) require visible linked attribution wherever API data is shown, require responsible caching and rate-limit compliance, and prohibit selling, licensing, renting, or otherwise commercializing API Data. Therefore:

- Do not expose TopDeck-sourced records as a paid data feed or resell/license them.
- Do not make TopDeck data a commercial feature or a commercial prediction input without written permission from TopDeck clarifying the permitted use of derived analytics/model outputs.
- Keep the connector opt-in; no API key is committed or assumed to exist.
- Show the linked TopDeck credit anywhere users see TopDeck-derived information.
- Honor API rate limits and refresh only as needed.
- If MERX's commercial plans change, obtain written clearance before enabling this source in commercial workflows.

Reference: https://topdeck.gg/developer-terms
API documentation: https://topdeck.gg/docs/tournaments-v2

## Data integrity

Every imported event keeps its provider event time and retrieval time. Future-dated events are rejected. Deck adoption is calculated only over imported public decklists and must not be described as the complete tournament field when decklist coverage is incomplete. Tournament adoption remains a research feature until walk-forward evaluation demonstrates improvement over price-only and simple baselines.
