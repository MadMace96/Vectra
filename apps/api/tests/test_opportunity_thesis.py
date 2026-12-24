from datetime import datetime, timezone

from app.opportunity_thesis import build_opportunity_thesis


AS_OF = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)


def base_candidate():
    return {
        "identity": {
            "name": "Example Card",
            "oracle_id": "oracle-1",
            "scryfall_id": "printing-1",
            "set_code": "tst",
            "collector_number": "123",
            "finish": "nonfoil",
            "image_uri": "https://cards.scryfall.io/normal/front/example.jpg",
        },
        "adoption": {
            "provider": "edhrec_sample",
            "independent_providers": ["edhrec_sample", "moxfield_sample"],
            "sampling_method": "recent_public_decklists_v1",
            "current_window_days": 30,
            "prior_window_days": 30,
            "current_decks": 24,
            "prior_decks": 12,
            "independent_builders_current": 18,
            "independent_builders_prior": 15,
            "sampled_decks_current": 500,
            "sampled_decks_prior": 500,
            "observed_at": "2026-12-22T12:00:00+00:00",
        },
        "market": {
            "scryfall_id": "printing-1",
            "finish": "nonfoil",
            "price_basis": "tcgplayer_market",
            "same_printing_start_price": 2.0,
            "same_printing_current_price": 2.1,
            "same_printing_observations": 15,
            "price_observation_age_days": 1,
            "comparison_window_days": 30,
            "same_printing_start_observed_at": "2026-11-23T11:00:00+00:00",
            "same_printing_current_observed_at": "2026-12-23T11:00:00+00:00",
            "cheapest_nm_nonfoil_window_days": 7,
            "cheapest_nm_nonfoil_start_price": 1.5,
            "cheapest_nm_nonfoil_price": 1.95,
            "cheapest_nm_nonfoil_start_basis": "lowest_nm_nonfoil",
            "cheapest_nm_nonfoil_basis": "lowest_nm_nonfoil",
            "cheapest_nm_nonfoil_start_printing_id": "printing-1",
            "cheapest_nm_nonfoil_current_printing_id": "printing-1",
            "cheapest_nm_nonfoil_start_checked_at": "2026-12-16T11:00:00+00:00",
            "cheapest_nm_nonfoil_checked_at": "2026-12-23T11:00:00+00:00",
        },
        "catalysts": [
            {
                "source": "official_wizards",
                "kind": "official_legality_change",
                "published_at": "2026-12-20T12:00:00+00:00",
                "first_seen_at": "2026-12-20T13:00:00+00:00",
                "url": "https://example.com/catalyst",
            },
            {
                "source": "deckbuilder_a",
                "kind": "new_commander",
                "published_at": "2026-12-21T12:00:00+00:00",
                "first_seen_at": "2026-12-21T13:00:00+00:00",
                "url": "https://example.com/deck",
            },
        ],
        "supply": {"reprint_status": "none_known"},
    }


def test_rising_adoption_before_repricing_is_emerging_opportunity():
    result = build_opportunity_thesis(base_candidate(), AS_OF)
    assert result["lane"] == "emerging_play_opportunity"
    assert result["adoption"]["growth_pct"] == 100.0
    assert result["adoption"]["current_inclusion_pct"] == 4.8
    assert result["adoption"]["prior_inclusion_pct"] == 2.4
    assert result["market"]["same_printing_change_usd"] == 0.1
    assert result["market"]["same_printing_change_pct"] == 5.0
    assert result["market"]["cheapest_nm_nonfoil_price"] == 1.95
    assert result["market"]["cheapest_nm_nonfoil_change_usd"] == 0.45
    assert result["market"]["cheapest_nm_nonfoil_change_pct"] == 30.0
    assert result["market"]["cheapest_nm_nonfoil_printing_changed"] is False
    assert result["resting_price_forecast"]["range"] is None
    assert result["confidence"] == "high"


def test_price_history_must_match_exact_printing_and_finish():
    candidate = base_candidate()
    candidate["market"]["scryfall_id"] = "different-printing"
    result = build_opportunity_thesis(candidate, AS_OF)
    assert result["market"]["same_printing_comparable"] is False
    assert result["market"]["same_printing_change_pct"] is None
    assert any("mismatched" in warning for warning in result["warnings"])


def test_cheapest_copy_is_not_substituted_for_same_printing_history():
    candidate = base_candidate()
    candidate["market"]["cheapest_nm_nonfoil_price"] = 1.25
    candidate["market"]["cheapest_nm_nonfoil_basis"] = "tcgplayer_market"
    result = build_opportunity_thesis(candidate, AS_OF)
    assert result["market"]["same_printing_change_pct"] == 5.0
    assert result["market"]["cheapest_nm_nonfoil_price"] is None
    assert result["market"]["cheapest_nm_nonfoil_verified"] is False


def test_future_catalyst_is_excluded_from_as_of_thesis():
    candidate = base_candidate()
    candidate["catalysts"].append({
        "source": "future_source",
        "kind": "new_commander",
        "published_at": "2026-12-24T12:00:00+00:00",
        "first_seen_at": "2026-12-24T12:00:00+00:00",
    })
    result = build_opportunity_thesis(candidate, AS_OF)
    assert "future_source" not in result["catalyst_sources"]
    assert len(result["catalysts"]) == 2


def test_zero_prior_adoption_is_newly_observed_not_infinite_growth():
    candidate = base_candidate()
    candidate["adoption"]["prior_decks"] = 0
    result = build_opportunity_thesis(candidate, AS_OF)
    assert result["adoption"]["state"] == "newly_observed"
    assert result["adoption"]["growth_pct"] is None


def test_falling_price_with_rising_adoption_is_separate_divergence_lane():
    candidate = base_candidate()
    candidate["market"]["same_printing_current_price"] = 1.5
    result = build_opportunity_thesis(candidate, AS_OF)
    assert result["lane"] == "adoption_price_divergence"


def test_unequal_windows_do_not_create_adoption_growth():
    candidate = base_candidate()
    candidate["adoption"]["prior_window_days"] = 14
    result = build_opportunity_thesis(candidate, AS_OF)
    assert result["adoption"]["eligible"] is False
    assert result["adoption"]["growth_pct"] is None


def test_catalyst_requires_first_seen_timestamp():
    candidate = base_candidate()
    candidate["catalysts"][0].pop("first_seen_at")
    result = build_opportunity_thesis(candidate, AS_OF)
    assert "official_wizards" not in result["catalyst_sources"]


def test_timezone_naive_as_of_is_rejected():
    try:
        build_opportunity_thesis(base_candidate(), datetime(2026, 12, 23, 12))
    except ValueError as exc:
        assert "timezone-aware" in str(exc)
    else:
        raise AssertionError("Expected timezone-naive as_of to be rejected.")



def test_cheapest_copy_printing_substitution_is_explicit():
    candidate = base_candidate()
    candidate["market"]["cheapest_nm_nonfoil_current_printing_id"] = "printing-2"
    result = build_opportunity_thesis(candidate, AS_OF)
    assert result["market"]["cheapest_nm_nonfoil_change_pct"] == 30.0
    assert result["market"]["cheapest_nm_nonfoil_printing_changed"] is True


def test_adoption_uses_inclusion_rate_not_raw_deck_count():
    candidate = base_candidate()
    candidate["adoption"]["sampled_decks_current"] = 1000
    result = build_opportunity_thesis(candidate, AS_OF)
    assert result["adoption"]["current_inclusion_pct"] == 2.4
    assert result["adoption"]["prior_inclusion_pct"] == 2.4
    assert result["adoption"]["growth_pct"] == 0.0
    assert result["adoption"]["state"] == "flat_or_early"


def test_price_freshness_does_not_upgrade_mismatched_printing_confidence():
    candidate = base_candidate()
    candidate["market"]["scryfall_id"] = "another-printing"
    result = build_opportunity_thesis(candidate, AS_OF)
    assert result["market"]["evidence_quality_score"] == 0
    assert result["confidence"] != "high"



def test_stale_same_printing_price_is_not_used_for_a_current_thesis():
    candidate = base_candidate()
    candidate["market"]["same_printing_current_observed_at"] = "2026-12-17T11:00:00+00:00"
    candidate["market"]["price_observation_age_days"] = 6
    result = build_opportunity_thesis(candidate, AS_OF)
    assert result["market"]["same_printing_comparable"] is False
    assert result["market"]["same_printing_change_pct"] is None



def test_price_history_window_must_match_its_timestamps():
    candidate = base_candidate()
    candidate["market"]["comparison_window_days"] = 7
    result = build_opportunity_thesis(candidate, AS_OF)
    assert result["market"]["same_printing_comparable"] is False
    assert result["market"]["same_printing_change_pct"] is None


def test_stale_cheapest_nm_nonfoil_quote_is_not_reported_as_current():
    candidate = base_candidate()
    candidate["market"]["cheapest_nm_nonfoil_checked_at"] = "2026-12-16T11:00:00+00:00"
    result = build_opportunity_thesis(candidate, AS_OF)
    assert result["market"]["cheapest_nm_nonfoil_verified"] is False
    assert result["market"]["cheapest_nm_nonfoil_price"] is None
