#!/usr/bin/env python3
"""Import a bounded printing cohort's recent TCGplayer history from MTGJSON.

The large AllPrices feed is streamed with ijson; only the selected printing UUIDs
are retained in memory and posted to the Vectra API.
"""
from __future__ import annotations

import argparse
import gzip
import json
import tempfile
import time
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import ijson
import requests

MTGJSON_BASE = "https://mtgjson.com/api/v5"
SCRYFALL_COLLECTION = "https://api.scryfall.com/cards/collection"
BULK_PRICES_URL = f"{MTGJSON_BASE}/AllPrices.json.gz"


def api_request_json(
    session: requests.Session,
    method: str,
    url: str,
    **kwargs: Any,
) -> dict[str, Any]:
    # The GitHub workflow can start a few seconds before Railway finishes deploying.
    # Retry transient route-not-ready responses; imports are idempotent upserts.
    last_error: Exception | None = None
    for attempt in range(18):
        try:
            response = session.request(method, url, **kwargs)
        except requests.RequestException as exc:
            last_error = exc
            if attempt < 17:
                time.sleep(10)
                continue
            raise
        if response.status_code in {404, 502, 503, 504} and attempt < 17:
            time.sleep(10)
            continue
        response.raise_for_status()
        return response.json()
    raise RuntimeError(f"API route did not become ready: {url}") from last_error


def api_get(session: requests.Session, api_url: str, token: str, path: str) -> dict[str, Any]:
    return api_request_json(
        session,
        "GET",
        f"{api_url.rstrip('/')}/api/v1/market/cardbase{path}",
        headers={"X-Vectra-Token": token, "Accept": "application/json"},
        timeout=(10, 60),
    )


def download_file(session: requests.Session, url: str, destination: Path) -> int:
    response = session.get(url, stream=True, timeout=(15, 180))
    response.raise_for_status()
    size = 0
    with destination.open("wb") as output:
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if chunk:
                output.write(chunk)
                size += len(chunk)
    return size


def load_prices_build_date(prices_path: Path) -> date:
    # Read only the small top-level metadata object before streaming the large data map.
    with gzip.open(prices_path, "rb") as source:
        metadata = next(ijson.items(source, "meta"), {})
    raw_date = (metadata or {}).get("date")
    if not raw_date:
        raise RuntimeError("MTGJSON AllPrices file did not include a build date.")
    return date.fromisoformat(str(raw_date)[:10])


def load_scryfall_set_codes(session: requests.Session, printings: list[dict[str, Any]]) -> dict[str, str]:
    set_codes: dict[str, str] = {}
    printing_ids = [str(item["scryfall_id"]) for item in printings]
    # Scryfall's collection endpoint accepts at most 75 identifiers per request.
    for start in range(0, len(printing_ids), 75):
        identifiers = [{"id": item} for item in printing_ids[start:start + 75]]
        response = session.post(
            SCRYFALL_COLLECTION,
            json={"identifiers": identifiers},
            headers={"User-Agent": "Vectra-MTGJSON-History/1.0", "Accept": "application/json"},
            timeout=(10, 90),
        )
        response.raise_for_status()
        payload = response.json()
        set_codes.update({
            str(card["id"]): str(card["set"]).upper()
            for card in payload.get("data", [])
            if card.get("id") and card.get("set")
        })
    return set_codes


def map_mtgjson_uuids(
    session: requests.Session,
    printings: list[dict[str, Any]],
    set_codes: dict[str, str],
) -> dict[str, str]:
    wanted = {item["scryfall_id"] for item in printings}
    uuid_to_scryfall: dict[str, str] = {}
    for set_code in sorted(set(set_codes.values())):
        url = f"{MTGJSON_BASE}/{set_code}.json.gz"
        response = session.get(url, timeout=(10, 90))
        if response.status_code == 404:
            print(f"MTGJSON set file not found: {set_code}")
            continue
        response.raise_for_status()
        try:
            payload = json.loads(gzip.decompress(response.content))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Could not decode MTGJSON set file {set_code}: {exc}") from exc
        cards = (payload.get("data") or {}).get("cards") or []
        for card in cards:
            scryfall_id = str((card.get("identifiers") or {}).get("scryfallId") or "")
            card_uuid = str(card.get("uuid") or "")
            if scryfall_id in wanted and card_uuid:
                uuid_to_scryfall[card_uuid] = scryfall_id
    return uuid_to_scryfall


def extract_tcgplayer_points(
    prices_path: Path,
    uuid_to_scryfall: dict[str, str],
    source_build_date: date,
) -> list[dict[str, str]]:
    cutoff = source_build_date - timedelta(days=89)
    points: list[dict[str, str]] = []
    found_uuids: set[str] = set()
    with gzip.open(prices_path, "rb") as source:
        for card_uuid, price_formats in ijson.kvitems(source, "data"):
            scryfall_id = uuid_to_scryfall.get(card_uuid)
            if not scryfall_id:
                continue
            found_uuids.add(card_uuid)
            paper = (price_formats or {}).get("paper") or {}
            tcgplayer = paper.get("tcgplayer") or {}
            if str(tcgplayer.get("currency") or "").upper() != "USD":
                continue
            retail = tcgplayer.get("retail") or {}
            for finish in ("normal", "foil", "etched"):
                dated_prices = retail.get(finish) or {}
                for raw_day, raw_price in dated_prices.items():
                    try:
                        observed_on = date.fromisoformat(str(raw_day)[:10])
                        price = Decimal(str(raw_price))
                    except (TypeError, ValueError, InvalidOperation):
                        continue
                    if observed_on < cutoff or observed_on > source_build_date:
                        continue
                    if not price.is_finite() or price <= 0:
                        continue
                    points.append({
                        "scryfall_id": scryfall_id,
                        "finish": finish,
                        "observed_on": observed_on.isoformat(),
                        "price": str(price),
                    })
    missing = len(set(uuid_to_scryfall) - found_uuids)
    if missing:
        print(f"MTGJSON price file had no entries for {missing} mapped printings.")
    return points


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", default=None)
    parser.add_argument("--token", default=None)
    args = parser.parse_args()

    import os
    api_url = args.api_url or os.environ.get("VECTRA_API_URL", "https://merx-api-production.up.railway.app")
    token = args.token or os.environ.get("VECTRA_API_TOKEN")
    if not token:
        raise SystemExit("VECTRA_API_TOKEN is required.")

    session = requests.Session()
    session.headers.update({"User-Agent": "Vectra-MTGJSON-History/1.0", "Accept": "application/json"})

    scope_limit = int(os.environ.get("MTGJSON_SCOPE_LIMIT", "200"))
    if not 1 <= scope_limit <= 200:
        raise RuntimeError("MTGJSON_SCOPE_LIMIT must be between 1 and 200.")
    scope = api_get(session, api_url, token, f"/mtgjson/scope?limit={scope_limit}")
    printings = scope.get("printings") or []
    if not printings:
        print(json.dumps({"status": "no_new_printings", "scope_limit": scope_limit}, sort_keys=True))
        return
    print(f"Using independent MTGJSON cohort: {len(printings)} printings (limit {scope_limit}).")

    set_codes = load_scryfall_set_codes(session, printings)
    uuid_to_scryfall = map_mtgjson_uuids(session, printings, set_codes)
    if not uuid_to_scryfall:
        raise RuntimeError("Could not map the selected Scryfall printings to MTGJSON UUIDs.")
    print(f"Mapped {len(uuid_to_scryfall)} of {len(printings)} printings to MTGJSON UUIDs.")

    with tempfile.TemporaryDirectory(prefix="vectra-mtgjson-") as temp_dir:
        prices_path = Path(temp_dir) / "AllPrices.json.gz"
        compressed_bytes = download_file(session, BULK_PRICES_URL, prices_path)
        print(f"Downloaded MTGJSON AllPrices: {compressed_bytes / (1024 * 1024):.1f} MiB compressed.")
        source_build_date = load_prices_build_date(prices_path)
        today = date.today()
        if source_build_date < today - timedelta(days=7):
            raise RuntimeError(f"MTGJSON build is stale: {source_build_date.isoformat()}.")
        print(f"MTGJSON AllPrices build date: {source_build_date.isoformat()}.")
        points = extract_tcgplayer_points(prices_path, uuid_to_scryfall, source_build_date)

    if not points:
        raise RuntimeError("MTGJSON did not return any TCGplayer USD retail history for this cohort.")
    latest_observation = max(date.fromisoformat(point["observed_on"]) for point in points)
    if latest_observation < source_build_date - timedelta(days=7):
        raise RuntimeError(
            f"MTGJSON history is not recent enough: latest point {latest_observation.isoformat()}, "
            f"build {source_build_date.isoformat()}."
        )

    total_upserted = 0
    for start in range(0, len(points), 5000):
        batch = points[start:start + 5000]
        result = api_request_json(
            session,
            "POST",
            f"{api_url.rstrip('/')}/api/v1/market/cardbase/mtgjson/import",
            json={"source_build_date": source_build_date.isoformat(), "points": batch},
            headers={"X-Vectra-Token": token, "Accept": "application/json"},
            timeout=(15, 120),
        )
        total_upserted += int(result.get("points_upserted") or 0)
        print(json.dumps(result, sort_keys=True))

    print(json.dumps({
        "status": "complete",
        "cohort_printings": len(printings),
        "mapped_printings": len(uuid_to_scryfall),
        "points_found": len(points),
        "points_upserted": total_upserted,
        "source_build_date": source_build_date.isoformat(),
        "latest_observation": latest_observation.isoformat(),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
