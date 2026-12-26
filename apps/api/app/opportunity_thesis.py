"""Explainable early-play opportunity scoring.

This is a deterministic evidence-composition layer, not a learned price model.
It deliberately keeps adoption, catalyst, and market evidence separate and
refuses to invent a resting-price forecast when no calibrated model is supplied.
"""
from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from typing import Any

from app.commander_synergy import score_commander_synergy


ENGINE_VERSION = "play-adoption-thesis-v1"
VALID_PRICE_BASES = {"tcgplayer_market", "vendor_sale_weighted", "lowest_nm_nonfoil"}


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if isfinite(result) else None


def _datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _known_catalysts(items: Any, as_of: datetime) -> list[dict[str, Any]]:
    known: list[dict[str, Any]] = []
    if not isinstance(items, list):
        return known
    for item in items:
        if not isinstance(item, dict):
            continue
        first_seen = _datetime(item.get("first_seen_at"))
        published = _datetime(item.get("published_at"))
        # Publication date is not proof Vectra had the information at that time.
        if first_seen is None or first_seen > as_of:
            continue
        row = dict(item)
        row["first_seen_at"] = first_seen.isoformat()
        row["published_at"] = published.isoformat() if published else None
        known.append(row)
    return known


def build_opportunity_thesis(candidate: dict[str, Any], as_of: datetime | str) -> dict[str, Any]:
    """Build a reviewable thesis from comparable, timestamped evidence.

    Adoption counts must represent distinct decklists, not card copies. Current
    and prior windows must be equal length and drawn from the same provider /
    sampling method. Market movement is accepted only for the same exact
    Scryfall printing and same finish. Cheapest-copy pricing is reported as a
    separate field and is never substituted into that time series.
    """
    cutoff = _datetime(as_of)
    if cutoff is None:
        raise ValueError("as_of must be a timezone-aware datetime.")

    identity = candidate.get("identity") if isinstance(candidate.get("identity"), dict) else {}
    adoption = candidate.get("adoption") if isinstance(candidate.get("adoption"), dict) else {}
    market = candidate.get("market") if isinstance(candidate.get("market"), dict) else {}
    supply = candidate.get("supply") if isinstance(candidate.get("supply"), dict) else {}

    printing_id = str(identity.get("scryfall_id") or "").strip() or None
    oracle_id = str(identity.get("oracle_id") or "").strip() or None
    identity_complete = bool(
        printing_id and oracle_id and identity.get("set_code")
        and identity.get("collector_number") and identity.get("finish")
    )

    current_decks = _number(adoption.get("current_decks"))
    prior_decks = _number(adoption.get("prior_decks"))
    builders = _number(adoption.get("independent_builders_current"))
    prior_builders = _number(adoption.get("independent_builders_prior"))
    sampled = _number(adoption.get("sampled_decks_current"))
    prior_sampled = _number(adoption.get("sampled_decks_prior"))
    sampling_method = str(adoption.get("sampling_method") or "").strip()
    current_window = _number(adoption.get("current_window_days"))
    prior_window = _number(adoption.get("prior_window_days"))
    adoption_provider = str(adoption.get("provider") or "").strip() or None
    adoption_observed = _datetime(adoption.get("observed_at"))
    comparable_windows = bool(
        current_window and prior_window and current_window == prior_window
        and adoption_provider and adoption_observed and adoption_observed <= cutoff
        and sampling_method
    )
    adoption_eligible = bool(
        comparable_windows and current_decks is not None and prior_decks is not None
        and current_decks >= 0 and prior_decks >= 0
        and builders is not None and builders >= 3
        and prior_builders is not None and prior_builders >= 3
        and sampled is not None and sampled >= current_decks
        and prior_sampled is not None and prior_sampled >= prior_decks
    )

    adoption_growth_pct: float | None = None
    current_inclusion_pct: float | None = None
    prior_inclusion_pct: float | None = None
    adoption_state = "unavailable"
    adoption_score = 0
    if adoption_eligible:
        current_inclusion_pct = round(current_decks / sampled * 100, 3)
        prior_inclusion_pct = round(prior_decks / prior_sampled * 100, 3)
        if prior_decks > 0 and prior_inclusion_pct > 0:
            adoption_growth_pct = round((current_inclusion_pct / prior_inclusion_pct - 1) * 100, 1)
            if adoption_growth_pct >= 200:
                adoption_score = 30
            elif adoption_growth_pct >= 100:
                adoption_score = 25
            elif adoption_growth_pct >= 50:
                adoption_score = 20
            elif adoption_growth_pct >= 20:
                adoption_score = 14
            elif adoption_growth_pct > 0:
                adoption_score = 8
            elif adoption_growth_pct < -50:
                adoption_score = -12
            elif adoption_growth_pct < -20:
                adoption_score = -8
            else:
                adoption_score = -3 if adoption_growth_pct < 0 else 3
            adoption_state = "accelerating" if adoption_growth_pct >= 20 else "declining" if adoption_growth_pct <= -20 else "flat_or_early"
        elif current_decks >= 3:
            # A zero prior denominator is not converted into infinite growth.
            adoption_state = "newly_observed"
            adoption_score = 8
        if builders >= 10 and prior_builders >= 10:
            adoption_score += 6
        elif builders >= 5 and prior_builders >= 5:
            adoption_score += 3
        adoption_score = max(-12, min(36, adoption_score))

    same_printing_id = str(market.get("scryfall_id") or "").strip() or None
    market_finish = str(market.get("finish") or "").strip().lower() or None
    price_basis = str(market.get("price_basis") or "").strip().lower() or None
    start_price = _number(market.get("same_printing_start_price"))
    current_price = _number(market.get("same_printing_current_price"))
    price_observations = _number(market.get("same_printing_observations"))
    price_age = _number(market.get("price_observation_age_days"))
    start_observed = _datetime(market.get("same_printing_start_observed_at"))
    current_observed = _datetime(market.get("same_printing_current_observed_at"))
    comparison_window_days = _number(market.get("comparison_window_days"))
    if price_age is None and current_observed is not None:
        price_age = (cutoff - current_observed).total_seconds() / 86400
    window_is_comparable = bool(
        start_observed and current_observed and comparison_window_days is not None
        and 7 <= comparison_window_days <= 90
        and abs((current_observed - start_observed).total_seconds() / 86400 - comparison_window_days) <= 3
    )
    current_price_is_fresh = bool(
        current_observed and current_observed <= cutoff
        and 0 <= (cutoff - current_observed).total_seconds() / 86400 <= 3
    )
    same_printing_comparable = bool(
        printing_id and same_printing_id == printing_id
        and market_finish == str(identity.get("finish") or "").strip().lower()
        and price_basis in VALID_PRICE_BASES
        and start_price is not None and current_price is not None
        and start_price > 0 and current_price >= 0
        and window_is_comparable and current_price_is_fresh
    )
    market_change_pct = round((current_price / start_price - 1) * 100, 1) if same_printing_comparable else None
    market_change_usd = round(current_price - start_price, 4) if same_printing_comparable else None
    market_quality = 0
    if same_printing_comparable and price_observations is not None:
        if price_observations >= 14:
            market_quality += 12
        elif price_observations >= 7:
            market_quality += 8
        elif price_observations >= 3:
            market_quality += 4
    if same_printing_comparable:
        if price_age is not None and 0 <= price_age <= 3:
            market_quality += 8
        elif price_age is not None and 3 < price_age <= 7:
            market_quality += 4

    cheapest_nm_nonfoil = _number(market.get("cheapest_nm_nonfoil_price"))
    cheapest_start_price = _number(market.get("cheapest_nm_nonfoil_start_price"))
    cheapest_basis = str(market.get("cheapest_nm_nonfoil_basis") or "").strip().lower()
    cheapest_start_basis = str(market.get("cheapest_nm_nonfoil_start_basis") or "").strip().lower()
    cheapest_checked = _datetime(market.get("cheapest_nm_nonfoil_checked_at"))
    cheapest_start_checked = _datetime(market.get("cheapest_nm_nonfoil_start_checked_at"))
    cheapest_window_days = _number(market.get("cheapest_nm_nonfoil_window_days")) or 7
    cheapest_current_fresh = bool(
        cheapest_checked and cheapest_checked <= cutoff
        and 0 <= (cutoff - cheapest_checked).total_seconds() / 86400 <= 3
    )
    cheapest_start_in_window = bool(
        cheapest_start_checked and cheapest_start_checked <= cutoff
        and 4 <= (cutoff - cheapest_start_checked).total_seconds() / 86400 <= 10
        and 4 <= cheapest_window_days <= 10
    )
    cheapest_start_printing_id = str(market.get("cheapest_nm_nonfoil_start_printing_id") or "").strip() or None
    cheapest_current_printing_id = str(market.get("cheapest_nm_nonfoil_current_printing_id") or "").strip() or None
    cheapest_is_verified = bool(
        cheapest_nm_nonfoil is not None and cheapest_nm_nonfoil >= 0
        and cheapest_start_price is not None and cheapest_start_price >= 0
        and cheapest_basis == "lowest_nm_nonfoil" and cheapest_start_basis == "lowest_nm_nonfoil"
        and cheapest_current_fresh and cheapest_start_in_window
        and cheapest_start_printing_id and cheapest_current_printing_id
    )
    cheapest_copy_change_pct = (
        round((cheapest_nm_nonfoil / cheapest_start_price - 1) * 100, 1)
        if cheapest_is_verified and cheapest_start_price > 0 else None
    )
    cheapest_copy_change_usd = (
        round(cheapest_nm_nonfoil - cheapest_start_price, 4)
        if cheapest_is_verified else None
    )
    cheapest_printing_changed = bool(
        cheapest_is_verified and cheapest_start_printing_id != cheapest_current_printing_id
    )

    catalysts = _known_catalysts(candidate.get("catalysts"), cutoff)
    catalyst_sources = {
        str(item.get("source") or "").strip().lower()
        for item in catalysts if str(item.get("source") or "").strip()
    }
    catalyst_score = min(20, len(catalyst_sources) * 7)
    if any(item.get("kind") in {"official_legality_change", "official_release", "official_rules_change"} for item in catalysts):
        catalyst_score = min(20, catalyst_score + 6)

    # Commander synergy is a discovery/thesis feature. It is timestamp-gated
    # and never changes the adaptive numeric price forecast.
    synergy_input = candidate.get("commander_synergy") if isinstance(candidate.get("commander_synergy"), dict) else {}
    synergy_first_seen = _datetime(synergy_input.get("first_seen_at"))
    synergy_known = bool(synergy_first_seen and synergy_first_seen <= cutoff)
    synergy_result = None
    if synergy_known and isinstance(synergy_input.get("commander"), dict) and isinstance(synergy_input.get("candidate"), dict):
        synergy_result = score_commander_synergy(synergy_input["commander"], synergy_input["candidate"])
    commander_synergy_score = (
        int(synergy_result.get("score") or 0)
        if synergy_result and synergy_result.get("eligible") else 0
    )

    price_positive = market_change_pct is not None and market_change_pct > 5
    price_negative = market_change_pct is not None and market_change_pct < -5
    adoption_positive = adoption_state in {"accelerating", "newly_observed"}
    adoption_negative = adoption_state == "declining"

    if adoption_positive and price_negative:
        lane = "adoption_price_divergence"
    elif adoption_positive and market_change_pct is not None and market_change_pct <= 10:
        lane = "emerging_play_opportunity"
    elif adoption_positive and price_positive:
        lane = "confirmed_play_and_market_mover"
    elif adoption_negative and price_negative:
        lane = "structural_decline_watch"
    elif commander_synergy_score >= 65 and not adoption_negative and (market_change_pct is None or market_change_pct <= 10):
        lane = "commander_synergy_watch"
    elif price_positive and not adoption_eligible:
        lane = "market_mover_unconfirmed_by_adoption"
    else:
        lane = "insufficient_evidence"

    # Up to 15 points can elevate an early mechanical discovery in the
    # evidence-triage score. This is not fed into price-forecast model weights.
    synergy_triage_bonus = min(15, round(commander_synergy_score * 0.15))
    score = max(0, min(100, adoption_score + catalyst_score + market_quality + (15 if identity_complete else 0) + synergy_triage_bonus))
    independent_adoption_sources = len({
        str(value).strip().lower()
        for value in (adoption.get("independent_providers") or [])
        if str(value).strip()
    }) if isinstance(adoption.get("independent_providers"), list) else (1 if adoption_provider and adoption_eligible else 0)

    if identity_complete and adoption_eligible and independent_adoption_sources >= 2 and same_printing_comparable and market_quality >= 12 and len(catalyst_sources) >= 2:
        confidence = "high"
    elif identity_complete and adoption_eligible and (builders or 0) >= 5 and (market_quality >= 4 or catalysts):
        confidence = "medium"
    elif adoption_eligible or catalysts or same_printing_comparable:
        confidence = "low"
    else:
        confidence = "insufficient"

    warnings: list[str] = []
    if not identity_complete:
        warnings.append("Exact printing identity is incomplete; do not compare or rank this candidate.")
    if not adoption_eligible:
        warnings.append("Comparable, sufficiently broad deck-adoption evidence is not available.")
    if same_printing_comparable is False:
        warnings.append("Same-printing price history is missing, stale, mismatched, or outside the declared comparison window; no price-change claim is made.")
    if not cheapest_is_verified:
        warnings.append("Cheapest credible NM nonfoil listing snapshots are missing, stale, or outside the seven-day comparison window.")
    elif cheapest_printing_changed:
        warnings.append("The cheapest NM nonfoil printing changed between snapshots; its price delta is not a same-printing return.")
    if not catalysts:
        warnings.append("No catalyst with a Vectra first-seen timestamp at or before the evaluation cutoff.")
    if synergy_input and not synergy_known:
        warnings.append("Commander synergy evidence is missing a valid Vectra first-seen timestamp or was first seen after the evaluation cutoff.")
    if synergy_known and synergy_result and not synergy_result.get("eligible"):
        warnings.append("Commander synergy candidate failed Commander color-identity or card-identity validation.")
    if supply.get("reprint_status") in {"announced", "spoiled", "in_product"}:
        warnings.append("Known reprint or new-product supply risk is present.")
    if price_observations is None or price_observations < 7:
        warnings.append("Price observation depth is limited; observations are not transaction counts or proof of liquidity.")

    return {
        "engine_version": ENGINE_VERSION,
        "as_of": cutoff.isoformat(),
        "identity": {
            "name": identity.get("name"),
            "oracle_id": oracle_id,
            "scryfall_id": printing_id,
            "set_code": identity.get("set_code"),
            "collector_number": identity.get("collector_number"),
            "finish": identity.get("finish"),
            "image_uri": identity.get("image_uri"),
            "complete": identity_complete,
        },
        "lane": lane,
        "score": score,
        "confidence": confidence,
        "adoption": {
            "state": adoption_state,
            "growth_pct": adoption_growth_pct,
            "current_inclusion_pct": current_inclusion_pct,
            "prior_inclusion_pct": prior_inclusion_pct,
            "current_decks": int(current_decks) if current_decks is not None else None,
            "prior_decks": int(prior_decks) if prior_decks is not None else None,
            "independent_builders_current": int(builders) if builders is not None else None,
            "independent_builders_prior": int(prior_builders) if prior_builders is not None else None,
            "sampling_method": sampling_method or None,
            "provider": adoption_provider,
            "eligible": adoption_eligible,
            "score": adoption_score,
        },
        "market": {
            "same_printing_comparable": same_printing_comparable,
            "price_basis": price_basis if same_printing_comparable else None,
            "same_printing_start_price": start_price if same_printing_comparable else None,
            "same_printing_current_price": current_price if same_printing_comparable else None,
            "same_printing_change_usd": market_change_usd,
            "same_printing_change_pct": market_change_pct,
            "same_printing_observations": int(price_observations) if price_observations is not None else None,
            "price_observation_age_days": int(price_age) if price_age is not None else None,
            "cheapest_nm_nonfoil_start_price": cheapest_start_price if cheapest_is_verified else None,
            "cheapest_nm_nonfoil_price": cheapest_nm_nonfoil if cheapest_is_verified else None,
            "cheapest_nm_nonfoil_change_usd": cheapest_copy_change_usd,
            "cheapest_nm_nonfoil_change_pct": cheapest_copy_change_pct,
            "cheapest_nm_nonfoil_start_printing_id": cheapest_start_printing_id if cheapest_is_verified else None,
            "cheapest_nm_nonfoil_current_printing_id": cheapest_current_printing_id if cheapest_is_verified else None,
            "cheapest_nm_nonfoil_printing_changed": cheapest_printing_changed,
            "cheapest_nm_nonfoil_verified": cheapest_is_verified,
            "evidence_quality_score": market_quality,
        },
        "catalysts": catalysts,
        "catalyst_sources": sorted(catalyst_sources),
        "commander_synergy": {
            "status": "available" if synergy_known and synergy_result and synergy_result.get("eligible") else "unavailable",
            "first_seen_at": synergy_first_seen.isoformat() if synergy_known else None,
            "score": commander_synergy_score if synergy_known else None,
            "triage_bonus": synergy_triage_bonus if synergy_known else 0,
            "evidence": synergy_result,
            "note": "Mechanical discovery evidence can nominate an early watch candidate; it does not alter the calibrated numeric price forecast.",
        },
        "catalyst_score": catalyst_score,
        "supply_risk": supply.get("reprint_status") or "unknown",
        "resting_price_forecast": {
            "status": "not_calibrated",
            "range": None,
            "horizon_days": 30,
            "reason": "No resting-price range is emitted until a walk-forward model has been calibrated and shown to beat simple baselines.",
        },
        "warnings": warnings,
        "methodology": (
            "Adoption uses distinct decklists in equal-length comparable windows, never card-copy counts. "
            "Catalysts count only when Vectra first-seen time is known by as_of. Price movement requires the "
            "same Scryfall printing and finish. Cheapest NM nonfoil is a separate spot quote, not a substitute "
            "for same-printing history. Price observations are not sales volume or executable liquidity. "
            "Commander synergy is a timestamped discovery/triage input only and does not alter the adaptive numeric price forecast. "
            "This score is an evidence triage aid, not a validated price prediction."
        ),
    }
