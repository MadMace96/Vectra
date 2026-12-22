"""Opt-in, lossless historical price archive for S3-compatible storage.

Monthly partitions are split into deterministic printing-ID shards. A targeted
read fetches only shards that can contain requested printings, not every row in
the month. The monthly manifest is published last as the partition commit
marker. PostgreSQL remains authoritative until a separate verified retention
migration is explicitly run.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Iterable, Iterator


ARCHIVE_FORMAT_VERSION = 2
ARCHIVE_SHARD_COUNT = 256
ARCHIVE_READ_WORKERS = 16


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


def _shard_for_printing(scryfall_id: str) -> int:
    digest = hashlib.sha256(scryfall_id.encode("utf-8")).digest()
    return int.from_bytes(digest[:2], "big") % ARCHIVE_SHARD_COUNT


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
    """Monthly, sharded objects stored in an S3-compatible bucket."""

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
    def month_prefix(month: date) -> str:
        return f"external-price-observations/{month.year:04d}/{month.month:02d}"

    @classmethod
    def month_manifest_key(cls, month: date) -> str:
        return f"{cls.month_prefix(month)}/manifest.json"

    @classmethod
    def object_key(cls, month: date, shard: int, version_id: str) -> str:
        if not 0 <= shard < ARCHIVE_SHARD_COUNT:
            raise ValueError("Archive shard is outside the supported range.")
        if not version_id or any(character not in "0123456789abcdef" for character in version_id):
            raise ValueError("Archive version ID must be lowercase hexadecimal.")
        return f"{cls.month_prefix(month)}/versions/{version_id}/{shard:03d}.jsonl.gz"

    def write_month_partition(self, month: date, rows: Iterable[object]) -> dict[str, object]:
        """Write all non-empty shards and publish the month manifest last."""
        grouped: dict[int, list[dict[str, str]]] = {}
        for row in rows:
            item = _row_dict(row)
            if item["observed_on"][:7] != f"{month.year:04d}-{month.month:02d}":
                raise ValueError("Every archived observation must belong to the requested month.")
            grouped.setdefault(_shard_for_printing(item["scryfall_id"]), []).append(item)

        shard_entries = []
        version_id = uuid4().hex
        natural_keys: set[tuple[str, ...]] = set()
        for shard, normalized in sorted(grouped.items()):
            normalized.sort(key=lambda item: (
                item["scryfall_id"], item["vendor"], item["finish"],
                item["price_type"], item["currency"], item["observed_on"],
            ))
            for item in normalized:
                natural_key = (
                    item["scryfall_id"], item["vendor"], item["finish"],
                    item["price_type"], item["currency"], item["observed_on"],
                )
                if natural_key in natural_keys:
                    raise ValueError("Archive partition contains duplicate observation keys.")
                natural_keys.add(natural_key)

            raw = b"".join(
                json.dumps(item, separators=(",", ":"), sort_keys=True).encode("utf-8") + b"\n"
                for item in normalized
            )
            compressed = gzip.compress(raw, compresslevel=9, mtime=0)
            checksum = hashlib.sha256(compressed).hexdigest()
            key = self.object_key(month, shard, version_id)
            first_date = min(item["observed_on"] for item in normalized)
            last_date = max(item["observed_on"] for item in normalized)
            shard_manifest = {
                "format_version": ARCHIVE_FORMAT_VERSION,
                "object_key": key,
                "shard": shard,
                "row_count": len(normalized),
                "sha256_compressed": checksum,
                "first_observed_on": first_date,
                "last_observed_on": last_date,
            }
            self.client.put_object(
                Bucket=self.bucket, Key=key, Body=compressed,
                ContentType="application/x-ndjson", ContentEncoding="gzip",
            )
            self.client.put_object(
                Bucket=self.bucket,
                Key=key + ".manifest.json",
                Body=json.dumps(shard_manifest, separators=(",", ":"), sort_keys=True).encode("utf-8"),
                ContentType="application/json",
            )
            shard_entries.append({
                "shard": shard,
                "object_key": key,
                "row_count": len(normalized),
                "sha256_compressed": checksum,
                "compressed_bytes": len(compressed),
                "first_observed_on": first_date,
                "last_observed_on": last_date,
            })

        if not shard_entries:
            raise ValueError("Cannot archive an empty month partition.")
        aggregate_checksum = hashlib.sha256(
            "".join(entry["sha256_compressed"] for entry in shard_entries).encode("ascii")
        ).hexdigest()
        manifest = {
            "format_version": ARCHIVE_FORMAT_VERSION,
            "month": month.strftime("%Y-%m"),
            "version_id": version_id,
            "row_count": len(natural_keys),
            "shard_count": len(shard_entries),
            "shards": shard_entries,
            "sha256_shards": aggregate_checksum,
            "compressed_bytes": sum(int(entry["compressed_bytes"]) for entry in shard_entries),
            "first_observed_on": min(entry["first_observed_on"] for entry in shard_entries),
            "last_observed_on": max(entry["last_observed_on"] for entry in shard_entries),
        }
        # The month manifest is the commit marker. Readers ignore shards until
        # every shard and its own integrity manifest have been uploaded.
        self.client.put_object(
            Bucket=self.bucket,
            Key=self.month_manifest_key(month),
            Body=json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode("utf-8"),
            ContentType="application/json",
        )
        return manifest

    def _get_month_manifest(self, month: date) -> dict[str, object] | None:
        key = self.month_manifest_key(month)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            response_code = getattr(exc, "response", {}).get("ResponseMetadata", {}).get("HTTPStatusCode")
            error_code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if response_code == 404 or error_code in ("NoSuchKey", "404", "NotFound"):
                return None
            raise
        manifest = json.loads(response["Body"].read())
        if manifest.get("format_version") != ARCHIVE_FORMAT_VERSION or manifest.get("month") != month.strftime("%Y-%m"):
            raise ValueError(f"Historical archive month manifest mismatch for {key}.")
        shards = manifest.get("shards")
        if not isinstance(shards, list):
            raise ValueError(f"Historical archive shard index is invalid for {key}.")
        shard_ids = [int(item["shard"]) for item in shards]
        version_id = str(manifest.get("version_id", ""))
        if (
            len(version_id) != 32
            or any(character not in "0123456789abcdef" for character in version_id)
            or len(shard_ids) != len(set(shard_ids))
            or any(shard < 0 or shard >= ARCHIVE_SHARD_COUNT for shard in shard_ids)
            or any(item.get("object_key") != self.object_key(month, int(item["shard"]), version_id) for item in shards)
        ):
            raise ValueError(f"Historical archive shard index contains invalid entries for {key}.")
        if (
            int(manifest.get("shard_count", -1)) != len(shards)
            or sum(int(item.get("row_count", 0)) for item in shards) != int(manifest.get("row_count", -1))
        ):
            raise ValueError(f"Historical archive month manifest counts do not match for {key}.")
        aggregate_checksum = hashlib.sha256(
            "".join(str(item.get("sha256_compressed", "")) for item in sorted(shards, key=lambda item: int(item["shard"]))).encode("ascii")
        ).hexdigest()
        if aggregate_checksum != manifest.get("sha256_shards"):
            raise ValueError(f"Historical archive month manifest checksum mismatch for {key}.")
        return manifest

    def _get_shard(
        self, month: date, shard: int, expected: dict[str, object]
    ) -> list[ArchivedPriceObservation]:
        key = str(expected.get("object_key", ""))
        if not key.startswith(self.month_prefix(month) + "/versions/"):
            raise ValueError(f"Historical archive shard path mismatch for {key}.")
        response = self.client.get_object(Bucket=self.bucket, Key=key)
        compressed = response["Body"].read()
        manifest_response = self.client.get_object(Bucket=self.bucket, Key=key + ".manifest.json")
        manifest = json.loads(manifest_response["Body"].read())
        if (
            manifest.get("format_version") != ARCHIVE_FORMAT_VERSION
            or manifest.get("object_key") != key
            or int(manifest.get("shard", -1)) != shard
        ):
            raise ValueError(f"Historical archive shard manifest mismatch for {key}.")
        checksum = hashlib.sha256(compressed).hexdigest()
        if checksum != manifest.get("sha256_compressed") or checksum != expected.get("sha256_compressed"):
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
        if (
            len(records) != int(manifest.get("row_count", -1))
            or len(records) != int(expected.get("row_count", -1))
        ):
            raise ValueError(f"Historical archive row-count mismatch for {key}.")
        natural_keys = set()
        for row in records:
            if row.observed_on.strftime("%Y-%m") != month.strftime("%Y-%m") or _shard_for_printing(row.scryfall_id) != shard:
                raise ValueError(f"Historical archive row is in the wrong month or shard for {key}.")
            natural_key = (
                row.scryfall_id, row.vendor, row.finish, row.price_type,
                row.currency, row.observed_on,
            )
            if natural_key in natural_keys:
                raise ValueError(f"Historical archive contains duplicate rows for {key}.")
            natural_keys.add(natural_key)
        dates = [row.observed_on.isoformat() for row in records]
        if (
            min(dates, default=None) != manifest.get("first_observed_on")
            or max(dates, default=None) != manifest.get("last_observed_on")
            or min(dates, default=None) != expected.get("first_observed_on")
            or max(dates, default=None) != expected.get("last_observed_on")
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
            manifest = self._get_month_manifest(month)
            if manifest is None:
                continue
            by_shard = {int(item["shard"]): item for item in manifest["shards"]}
            wanted_shards = sorted({_shard_for_printing(printing_id) for printing_id in wanted} & set(by_shard))
            if not wanted_shards:
                continue
            with ThreadPoolExecutor(max_workers=min(ARCHIVE_READ_WORKERS, len(wanted_shards))) as executor:
                shard_results = executor.map(
                    lambda shard: self._get_shard(month, shard, by_shard[shard]),
                    wanted_shards,
                )
                for records in shard_results:
                    results.extend(
                        row for row in records
                        if row.scryfall_id in wanted and cutoff <= row.observed_on <= through
                    )
        results.sort(key=lambda row: (row.scryfall_id, row.observed_on, row.finish))
        return results


def archive_store_from_env() -> S3HistoricalPriceArchive | None:
    enabled = os.getenv("HISTORICAL_ARCHIVE_ENABLED", "false").strip().lower()
    if enabled not in ("1", "true", "yes", "on"):
        return None
    return S3HistoricalPriceArchive.from_env()
