from app.commander_synergy import (
    discover_commander_synergy_candidates,
    extract_candidate_roles,
    extract_commander_mechanics,
    score_commander_synergy,
)


def test_omo_style_land_type_change_finds_gate_payoff():
    commander = {
        "name": "Land Type Commander",
        "oracle_id": "commander-1",
        "type_line": "Legendary Creature — Avatar",
        "oracle_text": "Lands you control with an everything counter are every land type.",
        "color_identity": ["G", "U"],
    }
    candidate = {
        "name": "Maze's End",
        "oracle_id": "candidate-1",
        "type_line": "Land — Gate",
        "oracle_text": "Return Maze's End to its owner's hand: Search your library for a Gate card.",
        "color_identity": [],
    }
    result = score_commander_synergy(commander, candidate)
    assert result["eligible"] is True
    assert result["score"] >= 30
    assert any(item["candidate_role"] == "gate_payoff" for item in result["evidence"])


def test_disa_style_graveyard_and_type_synergy():
    commander = {
        "name": "Graveyard Commander",
        "oracle_id": "commander-2",
        "type_line": "Legendary Creature — Human",
        "oracle_text": "Whenever a Lhurgoyf card is put into your graveyard, create a token.",
        "color_identity": ["B", "G", "R"],
    }
    candidate = {
        "name": "Graveyard Engine",
        "oracle_id": "candidate-2",
        "type_line": "Artifact",
        "oracle_text": "Creature cards in your graveyard are Lhurgoyfs. Discard a card: Draw a card.",
        "color_identity": [],
    }
    result = score_commander_synergy(commander, candidate)
    assert result["eligible"] is True
    assert result["score"] > 0
    assert "graveyard" in result["commander_mechanics"]


def test_color_identity_excludes_illegal_candidate():
    commander = {"name": "Blue Commander", "oracle_id": "c", "type_line": "Legendary Creature", "oracle_text": "Draw a card.", "color_identity": ["U"]}
    candidate = {"name": "Red Card", "oracle_id": "x", "type_line": "Creature", "oracle_text": "Whenever you draw a card, deal damage.", "color_identity": ["R"]}
    result = score_commander_synergy(commander, candidate)
    assert result["eligible"] is False
    assert "outside" in result["reason"]


def test_missing_color_identity_is_not_assumed_legal():
    commander = {"name": "Commander", "type_line": "Legendary Creature", "oracle_text": "Create a token.", "color_identity": ["G"]}
    candidate = {"name": "Candidate", "type_line": "Creature", "oracle_text": "Whenever a token enters.", "color_identity": None}
    result = score_commander_synergy(commander, candidate)
    assert result["eligible"] is False


def test_shared_subtype_adds_small_bonus_and_is_explained():
    commander = {"name": "Elf Commander", "type_line": "Legendary Creature — Elf Druid", "oracle_text": "Whenever you cast a spell, draw a card.", "color_identity": ["G"]}
    candidate = {"name": "Elf Support", "type_line": "Creature — Elf Warrior", "oracle_text": "Tap: Add one green mana.", "color_identity": ["G"]}
    result = score_commander_synergy(commander, candidate)
    assert result["score"] >= 5
    assert "elf" in result["shared_creature_subtypes"]


def test_mechanics_and_candidate_roles_are_explainable():
    commander = {"type_line": "Legendary Creature", "oracle_text": "Whenever you sacrifice an artifact, create a Treasure token.", "color_identity": ["B"]}
    candidate = {"type_line": "Artifact", "oracle_text": "Whenever an artifact enters the battlefield, draw a card.", "color_identity": []}
    assert "sacrifice" in extract_commander_mechanics(commander)
    assert "artifact_payoff" in extract_candidate_roles(candidate)



def test_market_discovery_returns_only_old_accessible_ordinary_printings():
    commander = {
        "name": "New Type-and-Graveyard Commander",
        "oracle_id": "new-commander",
        "type_line": "Legendary Creature — Avatar",
        "oracle_text": "Lands you control are every land type. Whenever a card is put into your graveyard, create a token.",
        "color_identity": ["B", "G", "U"],
    }
    candidate_card = {
        "name": "Old Gate Graveyard Card",
        "oracle_id": "old-card",
        "type_line": "Enchantment",
        "oracle_text": "For each card in your graveyard, get a benefit. Gates you control have an additional ability.",
        "color_identity": [],
    }
    base_signal = {
        "status": "forecast",
        "printing_id": "old-printing",
        "name": "Old Gate Graveyard Card",
        "latest_price": 1.25,
        "price_finish": "normal",
        "market_segment": "ordinary",
        "change_7d_pct": 0.0,
    }
    rows = [
        {"signal": base_signal, "card": candidate_card, "released_at": "2012-01-01", "is_older_than_one_year": True},
        {"signal": {**base_signal, "printing_id": "foil", "price_finish": "foil"}, "card": candidate_card, "released_at": "2012-01-01", "is_older_than_one_year": True},
        {"signal": {**base_signal, "printing_id": "premium", "market_segment": "premium_collector"}, "card": candidate_card, "released_at": "2012-01-01", "is_older_than_one_year": True},
        {"signal": {**base_signal, "printing_id": "expensive", "latest_price": 35.0}, "card": candidate_card, "released_at": "2012-01-01", "is_older_than_one_year": True},
    ]
    results = discover_commander_synergy_candidates([commander], rows, "2026-12-25T12:00:00+00:00")
    assert len(results) == 1
    assert results[0]["printing_id"] == "old-printing"
    assert results[0]["commander_synergy"]["score"] >= 50
