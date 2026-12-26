from app.commander_synergy import (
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
