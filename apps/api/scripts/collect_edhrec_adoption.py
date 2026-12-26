#!/usr/bin/env python3
"""Collect a bounded, polite daily sample of EDHREC Commander deck adoption."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.edhrec import aggregate_commander_pages, parse_commander_index  # noqa: E402

USER_AGENT = "Vectra-MTG-Market-Research/1.0 (daily sampled adoption; contact via project repository)"
MAX_RESPONSE_BYTES = 12 * 1024 * 1024


def fetch_json(url: str) -> dict:
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(request, timeout=25) as response:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("EDHREC response exceeded the 12 MiB safety cap")
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, (dict, list)):
        raise ValueError("EDHREC response was not a JSON object or list")
    return payload


def post_batch(api_url: str, token: str, rows: list[dict]) -> dict:
    body = json.dumps({"observations": rows}).encode("utf-8")
    request = Request(
        api_url.rstrip("/") + "/api/v1/market/cultural-signals/ingest-edhrec",
        data=body,
        method="POST",
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Vectra-Token": token,
        },
    )
    with urlopen(request, timeout=40) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    api_url = os.environ.get("VECTRA_API_URL", "").strip()
    token = os.environ.get("VECTRA_API_TOKEN", "").strip()
    if not api_url or not token:
        raise RuntimeError("VECTRA_API_URL and VECTRA_API_TOKEN are required")

    max_commanders = max(5, min(100, int(os.environ.get("EDHREC_MAX_COMMANDERS", "35"))))
    index_url = "https://json.edhrec.com/pages/commanders/year.json"
    index = fetch_json(index_url)
    commanders = parse_commander_index(index, max_commanders)
    if not commanders:
        raise RuntimeError("EDHREC commander index had no parseable commander rows")

    pages = []
    failures = []
    for commander in commanders:
        time.sleep(1.1)  # stay below one request per second with a small buffer, including after the index
        url = "https://json.edhrec.com/pages/commanders/" + commander["slug"] + ".json"
        try:
            payload = fetch_json(url)
            pages.append((commander["slug"], commander["name"], payload))
        except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            failures.append({"commander": commander["name"], "error": str(exc)[:180]})

    minimum_successful_pages = max(5, (len(commanders) * 4 + 4) // 5)
    if len(pages) < minimum_successful_pages:
        raise RuntimeError(
            f"Only {len(pages)} of {len(commanders)} EDHREC pages succeeded; "
            f"need at least {minimum_successful_pages} before writing a complete daily sample"
        )

    aggregate = aggregate_commander_pages(pages)
    if len(aggregate) < 100:
        raise RuntimeError(
            f"EDHREC sample contained only {len(aggregate)} unique cards; refusing to zero-fill from a suspiciously small sample"
        )
    now = datetime.now(timezone.utc)
    observed_at = now.isoformat()
    source_item_id = "daily:" + now.date().isoformat()
    sample_cohort_hash = hashlib.sha256(
        "|".join(sorted(slug for slug, _, _ in pages)).encode("utf-8")
    ).hexdigest()
    rows = [
        {
            "card_name": item["card_name"],
            "deck_count": item["deck_count"],
            "sampled_decks": item["sampled_decks"],
            "sampled_commander_count": item["sampled_commander_count"],
            "sample_cohort_hash": sample_cohort_hash,
            "source_item_id": source_item_id,
            "source_url": index_url,
            "observed_at": observed_at,
        }
        for item in sorted(aggregate.values(), key=lambda row: row["deck_count"], reverse=True)
    ]

    if len(rows) > 2500:
        raise RuntimeError(f"EDHREC sample produced {len(rows)} cards; refusing to split a complete daily snapshot")
    totals = post_batch(api_url, token, rows)

    print(json.dumps({
        "provider": "EDHREC unofficial frontend JSON",
        "sample_method": "top commander pages; card counts are observed top-list lower bounds, not total Commander adoption",
        "commanders_requested": len(commanders),
        "commander_pages_collected": len(pages),
        "commander_page_failures": failures[:10],
        "cards_aggregated": len(rows),
        "ingestion": totals,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
