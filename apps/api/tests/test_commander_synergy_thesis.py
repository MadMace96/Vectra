from datetime import datetime, timezone

from app.opportunity_thesis import build_opportunity_thesis


def _candidate(first_seen_at):
    return {
        "identity": {
            "name": "Old Graveyard Card",
            "oracle_id": "candidate-oracle",
            "scryfall_id": "candidate-printing",
            "set_code": "old",
            "collector_number": "42",
            "finish": "nonfoil",
        },
        "adoption": {},
        "market": {},
        "supply": {"reprint_status": "unknown"},
        "commander_synergy": {
            "first_seen_at": first_seen_at,
            "commander": {
                "name": "New Graveyard Commander",
                "oracle_id": "commander-oracle",
                "type_line": "Legendary Creature — Human",
                "oracle_text": "Whenever you discard a card or a card is put into your graveyard, create a token.",
                "color_identity": ["B", "G"],
            },
            "candidate": {
                "name": "Old Graveyard Card",
                "oracle_id": "candidate-oracle",
                "type_line": "Creature",
                "oracle_text": "Whenever you discard a card, draw a card. For each creature card in your graveyard, get a bonus. Return target creature card from your graveyard to the battlefield.",
                "color_identity": [],
            },
        },
    }


def test_timestamped_commander_synergy_can_create_an_early_watch():
    result = build_opportunity_thesis(
        _candidate("2026-12-24T12:00:00+00:00"),
        datetime(2026, 12, 25, 12, tzinfo=timezone.utc),
    )
    assert result["lane"] == "commander_synergy_watch"
    assert result["commander_synergy"]["status"] == "available"
    assert result["commander_synergy"]["score"] >= 65
    assert result["commander_synergy"]["triage_bonus"] > 0
    assert result["resting_price_forecast"]["range"] is None


def test_future_commander_synergy_cannot_leak_into_as_of_thesis():
    result = build_opportunity_thesis(
        _candidate("2026-12-26T12:00:00+00:00"),
        datetime(2026, 12, 25, 12, tzinfo=timezone.utc),
    )
    assert result["lane"] == "insufficient_evidence"
    assert result["commander_synergy"]["status"] == "unavailable"
    assert result["commander_synergy"]["score"] is None
    assert any("first-seen timestamp" in warning for warning in result["warnings"])
