"""Commander-to-card mechanical synergy discovery.

This is a transparent Oracle-text heuristic, not a comprehensive Magic rules
engine. It discovers explainable candidate relationships and deliberately
keeps them separate from calibrated price forecasts.
"""
from __future__ import annotations

import re
from typing import Any


ENGINE_VERSION = "commander-synergy-heuristic-v1"

# Commander mechanics map to older-card functions that can enable, amplify,
# or pay off the commander's text. Points are ranking weights, not probabilities.
_SUPPORT = {
    "graveyard": {
        "graveyard_payoff": 28, "graveyard_setup": 22, "reanimation": 20,
        "discard_outlet": 15, "death_payoff": 12,
    },
    "discard": {
        "discard_payoff": 28, "madness": 26, "graveyard_setup": 18,
        "discard_outlet": 14,
    },
    "creature_type_change": {
        "creature_type_matters": 30, "tribal_payoff": 26,
        "type_change": 22, "changeling": 20,
    },
    "land_type_change": {
        "land_type_matters": 30, "gate_payoff": 30, "landfall_payoff": 16,
    },
    "counters": {
        "proliferate": 28, "counter_doubling": 26, "counter_payoff": 18,
    },
    "artifact": {
        "artifact_payoff": 22, "artifact_recursion": 22,
        "artifact_sacrifice": 18, "artifact_cost_reduction": 14,
    },
    "tokens": {
        "token_doubler": 28, "token_payoff": 20, "token_sacrifice": 18,
    },
    "sacrifice": {
        "death_payoff": 26, "sacrifice_outlet": 22,
        "token_generation": 16, "graveyard_payoff": 12,
    },
    "cast_spells": {
        "spell_payoff": 26, "spell_copy": 24, "instant_sorcery_support": 16,
    },
    "enters_battlefield": {
        "blink": 28, "etb_payoff": 24, "flicker": 24,
    },
    "landfall": {
        "landfall_payoff": 28, "extra_land_drops": 24,
        "land_recursion": 18,
    },
    "life_gain": {
        "life_gain_payoff": 26, "life_payment_payoff": 14,
    },
    "energy": {"energy_payoff": 30, "energy_generation": 18},
    "treasure": {"treasure_payoff": 26, "artifact_payoff": 12},
    "food": {"food_payoff": 26, "artifact_payoff": 10},
    "clue": {"clue_payoff": 26, "artifact_payoff": 10},
}

_PATTERNS = {
    "graveyard": r"graveyard|from your graveyard|put .* into .* graveyard",
    "discard": r"discard|discards",
    "creature_type_change": r"every creature type|all creature types|chosen creature type|creature types? of your choice|becomes? .* creature type",
    "land_type_change": r"every land type|all land types|land types? of your choice|becomes? .* land type",
    "counters": r"counter on|counters on|proliferate",
    "artifact": r"artifact",
    "tokens": r"create .* token|tokens? you control",
    "sacrifice": r"sacrifice",
    "cast_spells": r"whenever you cast|instant or sorcery|cast an instant|cast a sorcery",
    "enters_battlefield": r"enters the battlefield|enters under your control",
    "landfall": r"landfall|whenever a land enters",
    "life_gain": r"gain .* life|whenever you gain life",
    "energy": r"energy counter|\{e\}",
    "treasure": r"treasure token|treasures you control",
    "food": r"food token|foods you control",
    "clue": r"clue token|clues you control",
}

_CANDIDATE_PATTERNS = {
    "graveyard_payoff": r"whenever .* (?:card|creature|permanent).* graveyard|for each .* card in your graveyard|cards? in your graveyard",
    "graveyard_setup": r"mill |mills |put the top .* cards? .* graveyard|put .* from your hand into your graveyard",
    "reanimation": r"return .* from your graveyard to the battlefield|put .* from your graveyard onto the battlefield",
    "discard_outlet": r"discard a card|discard .* card",
    "discard_payoff": r"whenever .* discarded|whenever you discard|whenever an opponent discards",
    "madness": r"madness",
    "creature_type_matters": r"creatures? of the chosen type|creatures? you control .* type|whenever .* creature type",
    "tribal_payoff": r"creatures? of the chosen type|other .* creatures? you control|creatures? you control get",
    "type_change": r"becomes? every creature type|all creature types|chosen creature type|every land type|all land types",
    "changeling": r"changeling|every creature type",
    "land_type_matters": r"gate|land types?|lands? you control .* type",
    "gate_payoff": r"gate|maze's end|gates you control",
    "landfall_payoff": r"landfall|whenever a land enters",
    "proliferate": r"proliferate",
    "counter_doubling": r"double the number of .* counters|twice that many .* counters",
    "counter_payoff": r"whenever .* counter is put|for each counter on",
    "artifact_payoff": r"artifact you control|whenever an artifact|artifact creatures? you control",
    "artifact_recursion": r"return .* artifact .* graveyard|artifact card .* graveyard",
    "artifact_sacrifice": r"sacrifice an artifact|whenever you sacrifice an artifact",
    "artifact_cost_reduction": r"artifact spells? you cast cost",
    "token_doubler": r"if .* create .* token.* create .* token|twice that many tokens|additional token",
    "token_payoff": r"whenever .* token|tokens? you control get|for each token",
    "token_sacrifice": r"sacrifice a token|whenever you sacrifice a token",
    "death_payoff": r"whenever .* creature dies|whenever a creature you control dies",
    "sacrifice_outlet": r"sacrifice a creature:|sacrifice another creature:",
    "token_generation": r"create .* token",
    "spell_payoff": r"whenever you cast .* instant|whenever you cast .* sorcery|instant and sorcery spells? you cast",
    "spell_copy": r"copy target .* spell|copy that spell|copy an instant|copy a sorcery",
    "instant_sorcery_support": r"instant or sorcery|instant and sorcery",
    "blink": r"exile .* then return .* to the battlefield|exile .* return .* battlefield",
    "etb_payoff": r"whenever .* enters the battlefield|when .* enters the battlefield",
    "flicker": r"flicker|blink",
    "extra_land_drops": r"you may play .* additional land|play an additional land",
    "land_recursion": r"return .* land .* from your graveyard|lands? from your graveyard",
    "life_gain_payoff": r"whenever you gain life|if you would gain life",
    "life_payment_payoff": r"pay .* life|whenever you pay life",
    "energy_payoff": r"for each energy|spend .* energy|energy counters? you have",
    "energy_generation": r"get .* energy|gain .* energy",
    "treasure_payoff": r"treasure tokens? you control|whenever .* treasure|sacrifice a treasure",
    "food_payoff": r"food tokens? you control|whenever .* food|sacrifice a food",
    "clue_payoff": r"clue tokens? you control|whenever .* clue|sacrifice a clue",
}


def _text(card: dict[str, Any]) -> str:
    parts = [card.get("name"), card.get("type_line"), card.get("oracle_text")]
    faces = card.get("card_faces")
    if isinstance(faces, list):
        for face in faces:
            if isinstance(face, dict):
                parts.extend([face.get("type_line"), face.get("oracle_text")])
    return " ".join(str(part) for part in parts if part).casefold()


def _identity(card: dict[str, Any]) -> set[str] | None:
    value = card.get("color_identity")
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        return None
    return {item.upper() for item in value}


def extract_commander_mechanics(card: dict[str, Any]) -> list[str]:
    """Extract broad mechanical hooks from the commander's Oracle text."""
    text = _text(card)
    return sorted(tag for tag, pattern in _PATTERNS.items() if re.search(pattern, text))


def extract_candidate_roles(card: dict[str, Any]) -> list[str]:
    """Extract older-card functions that can support or pay off a Commander."""
    text = _text(card)
    return sorted(role for role, pattern in _CANDIDATE_PATTERNS.items() if re.search(pattern, text))


def score_commander_synergy(commander: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Return an explainable 0–100 mechanical relationship score.

    The score is a discovery rank only. It is not a rules-engine verdict,
    adoption measurement, price forecast, or probability of appreciation.
    """
    commander_id = str(commander.get("oracle_id") or "")
    candidate_id = str(candidate.get("oracle_id") or "")
    if commander_id and candidate_id and commander_id == candidate_id:
        return {"eligible": False, "score": 0, "reason": "The commander and candidate are the same Oracle card."}

    commander_colors = _identity(commander)
    candidate_colors = _identity(candidate)
    if commander_colors is None or candidate_colors is None:
        return {"eligible": False, "score": 0, "reason": "Both color identities are required to verify Commander legality."}
    if not candidate_colors.issubset(commander_colors):
        return {"eligible": False, "score": 0, "reason": "Candidate color identity is outside the commander's color identity."}

    mechanics = extract_commander_mechanics(commander)
    roles = set(extract_candidate_roles(candidate))
    evidence: list[dict[str, Any]] = []
    for mechanic in mechanics:
        for role, points in _SUPPORT.get(mechanic, {}).items():
            if role in roles:
                evidence.append({
                    "commander_mechanic": mechanic,
                    "candidate_role": role,
                    "points": points,
                    "explanation": f"Commander mechanic '{mechanic.replace('_', ' ')}' is supported by candidate role '{role.replace('_', ' ')}'.",
                })

    # A candidate that explicitly shares a named creature subtype with the
    # Commander receives a modest bonus; generic shared words do not count.
    commander_type = str(commander.get("type_line") or "")
    candidate_type = str(candidate.get("type_line") or "")
    subtype_match = re.search(r"—\s*(.+)$", commander_type)
    shared_subtypes: list[str] = []
    if subtype_match:
        for subtype in re.split(r"\s+", subtype_match.group(1).casefold()):
            if len(subtype) > 2 and re.search(r"(?<![a-z])" + re.escape(subtype) + r"(?![a-z])", candidate_type.casefold()):
                shared_subtypes.append(subtype)
    subtype_bonus = min(15, 5 * len(set(shared_subtypes)))
    raw_score = sum(item["points"] for item in evidence) + subtype_bonus
    score = min(100, raw_score)
    confidence = "high" if score >= 65 and len(evidence) >= 2 else "medium" if score >= 35 else "low" if score > 0 else "none"
    reasons = [item["explanation"] for item in evidence]
    if shared_subtypes:
        reasons.append("Shared creature subtype: " + ", ".join(sorted(set(shared_subtypes))))
    if not reasons:
        reasons.append("No specific mechanical relationship was detected by the current heuristic.")

    return {
        "engine_version": ENGINE_VERSION,
        "eligible": True,
        "score": score,
        "confidence": confidence,
        "commander": {"name": commander.get("name"), "oracle_id": commander_id or None},
        "candidate": {"name": candidate.get("name"), "oracle_id": candidate_id or None},
        "commander_mechanics": mechanics,
        "candidate_roles": sorted(roles),
        "shared_creature_subtypes": sorted(set(shared_subtypes)),
        "evidence": evidence,
        "reason": "; ".join(reasons),
        "methodology": "Oracle-text pattern heuristic with Commander color-identity validation. Scores rank mechanical relationships; they do not prove rules interactions or market demand.",
    }


def discover_commander_synergy_candidates(
    commanders: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    as_of: str,
    limit: int = 15,
    minimum_score: int = 50,
) -> list[dict[str, Any]]:
    """Rank older, accessible market printings against recently released Commanders.

    Candidate rows contain a market signal, an Oracle card object, a release
    date, and a market segment. Only ordinary, nonfoil printings in the
    $0.50–$20 band and at least one year old are eligible. The result is an
    early-discovery watchlist, not a price forecast or proof of liquidity.
    """
    ranked: list[dict[str, Any]] = []
    seen_printings: set[str] = set()
    for row in candidates:
        signal = row.get("signal") if isinstance(row.get("signal"), dict) else {}
        card = row.get("card") if isinstance(row.get("card"), dict) else {}
        printing_id = str(signal.get("printing_id") or "")
        if not printing_id or printing_id in seen_printings:
            continue
        if signal.get("status") != "forecast" or signal.get("market_segment") != "ordinary":
            continue
        finish = str(signal.get("price_finish") or "").casefold()
        if finish not in {"normal", "nonfoil"}:
            continue
        try:
            price = float(signal.get("latest_price"))
        except (TypeError, ValueError, OverflowError):
            continue
        if not 0.50 <= price <= 20.00:
            continue
        # Avoid promoting obvious late-stage repricing as an early discovery.
        try:
            change_7d = float(signal.get("change_7d_pct") or 0)
            change_30d = float(signal.get("change_30d_pct") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if change_7d > 20 or change_30d > 50:
            continue
        released_at = str(row.get("released_at") or "")
        if len(released_at) < 10 or released_at[:10] > as_of[:10]:
            continue
        # The caller supplies an ISO date. Avoid datetime dependencies in the
        # hot inner loop; the caller has already filtered old printing dates.
        if row.get("is_older_than_one_year") is not True:
            continue

        best: dict[str, Any] | None = None
        best_commander: dict[str, Any] | None = None
        matches: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for commander in commanders:
            result = score_commander_synergy(commander, card)
            if not result.get("eligible") or int(result.get("score") or 0) < minimum_score:
                continue
            matches.append((result, commander))
            if best is None or int(result["score"]) > int(best["score"]):
                best = result
                best_commander = commander
        if best is None or best_commander is None:
            continue

        cross_commander_count = len({
            str(commander.get("oracle_id") or commander.get("name") or "")
            for _, commander in matches
        })
        cross_commander_bonus = min(10, max(0, (cross_commander_count - 1) * 2))
        combined_score = min(100, int(best["score"]) + cross_commander_bonus)
        seen_printings.add(printing_id)
        output = dict(signal)
        output["commander_synergy"] = {
            "status": "available",
            "first_seen_at": as_of,
            "score": combined_score,
            "single_commander_score": best["score"],
            "cross_commander_count": cross_commander_count,
            "cross_commander_bonus": cross_commander_bonus,
            "confidence": best["confidence"],
            "commander": best_commander,
            "other_matching_commanders": [
                {"name": commander.get("name"), "oracle_id": commander.get("oracle_id")}
                for result, commander in matches
                if commander is not best_commander
            ],
            "candidate": card,
            "evidence": best,
            "note": "Mechanical discovery heuristic only; cross-Commander utility is a small ranking bonus. Adoption, supply depth, and future price movement require independent validation.",
        }
        ranked.append(output)

    ranked.sort(
        key=lambda item: (
            -int((item.get("commander_synergy") or {}).get("score") or 0),
            abs(float(item.get("change_7d_pct") or 0)),
            float(item.get("latest_price") or 0),
            str(item.get("name") or "").casefold(),
        )
    )
    return ranked[:max(1, min(int(limit), 15))]
