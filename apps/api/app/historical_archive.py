"""Opt-in, lossless historical price archive for S3-compatible storage.

The archive uses monthly gzip-compressed JSON Lines so it can run without a
large dataframe/Parquet dependency. Every source dimension and raw decimal is
preserved. This module never deletes PostgreSQL rows; archival and retention
are deliberately separate, operator-controlled steps.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Iterable, Iterator


@dataclass(frozen=True)
class ArchivedPriceObservation:
    scryfall_id: str
    vendor: str
    finish: str
    price_type: str
    currency: str
    observed_on: date
    raw_price: Decimal
    provider: str
    captured_at: datetime


def _month_starts(start: date, end: date) -> Iterator[date]:
    current = date(start.year, start.month, 1)
    last = date(end.year, end.month, 1)
    while current <= last:
        yield current
        current = date(current.year + (current.month == 12), 1 if current.month == 12 else current.month + 1, 1)


def _row_dict(row: object) -> dict[str, str]:
    captured = getattr(row, "captured_at", None) or datetime.now(timezone.utc)
    if captured.tzinfo is None:
        captured = captured.replace(tzinfo=timezone.utc)
    return {
        "scryfall_id": str(getattr(row, "scryfall_id")),
        "vendor": str(getattr(row, "vendor")),
        "finish": str(getattr(row, "finish")),
        "price_type": str(getattr(row, "price_type")),
        "currency": str(getattr(row, "currency")),
        "observed_on": getattr(row, "observed_on").isoformat(),
        "raw_price": str(getattr(row, "raw_price")),
        "provider": str(getattr(row, "provider", "cardbase")),
        "captured_at": captured.astimezone(timezone.utc).isoformat(),
    }


class S3HistoricalPriceArchive:
    """Monthly immutable-style objects stored in an S3-compatible bucket."""

    def __init__(self, bucket: str, client):
        self.bucket = bucket
        self.client = client

    @classmethod
    def from_env(cls) -> "S3HistoricalPriceArchive":
        bucket = os.getenv("HISTORICAL_ARCHIVE_BUCKET")
        endpoint = os.getenv("HISTORICAL_ARCHIVE_ENDPOINT_URL")
        access_key = os.getenv("HISTORICAL_ARCHIVE_ACCESS_KEY_ID")
        secret_key = os.getenv("HISTORICAL_ARCHIVE_SECRET_ACCESS_KEY")
        if not all((bucket, endpoint, access_key, secret_key)):
            raise RuntimeError(
                "Historical archive is enabled but bucket, endpoint, and credentials are incomplete."
            )
        import boto3

        client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=os.getenv("HISTORICAL_ARCHIVE_REGION", "auto"),
        )
        return cls(bucket, client)

    @staticmethod
    def object_key(month: date) -> str:
        return f"external-price-observations/{month.year:04d}/{month.month:02d}.jsonl.gz"

    def write_month_partition(self, month: date, rows: Iterable[object]) -> dict[str, object]:
        """Write one complete month and a checksum manifest; never deletes source rows."""
        normalized = [_row_dict(row) for row in rows]
        if any(item["observed_on"][:7] != f"{month.year:04d}-{month.month:02d}" for item in normalized):
            raise ValueError("Every archived observation must belong to the requested month.")
        normalized.sort(key=lambda item: (
            item["scryfall_id"], item["vendor"], item["finish"],
            item["price_type"], item["currency"], item["observed_on"],
        ))
        natural_keys = [
            (item["scryfall_id"], item["vendor"], item["finish"],
             item["price_type"], item["currency"], item["observed_on"])
            for item in normalized
        ]
        if len(natural_keys) != len(set(natural_keys)):
            raise ValueError("Archive partition contains duplicate observation keys.")
        raw = b"".join(
            json.dumps(item, separators=(",", ":"), sort_keys=True).encode("utf-8") + b"\n"
            for item in normalized
        )
        compressed = gzip.compress(raw, compresslevel=9, mtime=0)
        checksum = hashlib.sha256(compressed).hexdigest()
        key = self.object_key(month)
        self.client.put_object(
            Bucket=self.bucket, Key=key, Body=compressed,
            ContentType="application/x-ndjson", ContentEncoding="gzip",
        )
        manifest = {
            "format_version": 1,
            "object_key": key,
            "compression": "gzip",
            "row_count": len(normalized),
            "sha256_compressed": checksum,
            "first_observed_on": min((item["observed_on"] for item in normalized), default=None),
            "last_observed_on": max((item["observed_on"] for item in normalized), default=None),
        }
        self.client.put_object(
            Bucket=self.bucket,
            Key=key + ".manifest.json",
            Body=json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode("utf-8"),
            ContentType="application/json",
        )
        return manifest

    def _get_month(self, month: date) -> list[ArchivedPriceObservation]:
        key = self.object_key(month)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            response_code = getattr(exc, "response", {}).get("ResponseMetadata", {}).get("HTTPStatusCode")
            error_code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if response_code == 404 or error_code in ("NoSuchKey", "404", "NotFound"):
                return []
            raise
        compressed = response["Body"].read()
        manifest_response = self.client.get_object(Bucket=self.bucket, Key=key + ".manifest.json")
        manifest = json.loads(manifest_response["Body"].read())
        if manifest.get("format_version") != 1 or manifest.get("object_key") != key:
            raise ValueError(f"Historical archive manifest mismatch for {key}.")
        if hashlib.sha256(compressed).hexdigest() != manifest.get("sha256_compressed"):
            raise ValueError(f"Historical archive checksum mismatch for {key}.")
        records = []
        for line in gzip.decompress(compressed).splitlines():
            if not line:
                continue
            item = json.loads(line)
            records.append(ArchivedPriceObservation(
                scryfall_id=item["scryfall_id"],
                vendor=item["vendor"],
                finish=item["finish"],
                price_type=item["price_type"],
                currency=item["currency"],
                observed_on=date.fromisoformat(item["observed_on"]),
                raw_price=Decimal(item["raw_price"]),
                provider=item["provider"],
                captured_at=datetime.fromisoformat(item["captured_at"]),
            ))
        if len(records) != int(manifest.get("row_count", -1)):
            raise ValueError(f"Historical archive row-count mismatch for {key}.")
        dates = [row.observed_on.isoformat() for row in records]
        if (
            min(dates, default=None) != manifest.get("first_observed_on")
            or max(dates, default=None) != manifest.get("last_observed_on")
        ):
            raise ValueError(f"Historical archive date-range mismatch for {key}.")
        return records

    def read_observations(
        self, printing_ids: list[str], cutoff: date, through: date
    ) -> list[ArchivedPriceObservation]:
        if not printing_ids or through < cutoff:
            return []
        wanted = set(printing_ids)
        results = []
        for month in _month_starts(cutoff, through):
            for row in self._get_month(month):
                if row.scryfall_id in wanted and cutoff <= row.observed_on <= through:
                    results.append(row)
        results.sort(key=lambda row: (row.scryfall_id, row.observed_on, row.finish))
        return results


def archive_store_from_env() -> S3HistoricalPriceArchive | None:
    enabled = os.getenv("HISTORICAL_ARCHIVE_ENABLED", "false").strip().lower()
    if enabled not in ("1", "true", "yes", "on"):
        return None
    return S3HistoricalPriceArchive.from_env()
