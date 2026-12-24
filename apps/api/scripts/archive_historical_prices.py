"""Safely export one complete month of raw external price history.

Dry-run is the default. --write uploads the partition and manifest, reads the
object back, and compares every natural key and exact value. It never deletes
or updates PostgreSQL rows.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from botocore.exceptions import ClientError
from sqlalchemy import select

from app.database import get_session_factory
from app.historical_archive import S3HistoricalPriceArchive
from app.models import ExternalPriceObservation


def parse_month(value: str) -> date:
    try:
        parsed = date.fromisoformat(value + "-01")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Month must use YYYY-MM format.") from exc
    if len(value) != 7:
        raise argparse.ArgumentTypeError("Month must use YYYY-MM format.")
    return parsed


def next_month(month: date) -> date:
    return date(month.year + (month.month == 12), 1 if month.month == 12 else month.month + 1, 1)


def normalize_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def row_signature(row: object) -> tuple:
    return (
        str(row.scryfall_id),
        str(row.vendor),
        str(row.finish),
        str(row.price_type),
        str(row.currency),
        row.observed_on,
        Decimal(str(row.raw_price)),
        str(row.provider),
        normalize_datetime(row.captured_at),
    )


def verify_archived_partition(archive: S3HistoricalPriceArchive, rows: list[object], month: date) -> int:
    """Read an existing R2 partition and compare every source row without writing."""
    if not rows:
        raise ValueError(f"No source rows found for {month:%Y-%m}; nothing to verify.")
    end = next_month(month)
    archived_rows = archive.read_observations(
        sorted({row.scryfall_id for row in rows}), month, end - timedelta(days=1)
    )
    expected = sorted(row_signature(row) for row in rows)
    actual = sorted(row_signature(row) for row in archived_rows)
    if expected != actual:
        raise RuntimeError(
            f"READ-BACK VERIFICATION FAILED for {month:%Y-%m}: "
            f"source={len(expected)} archive={len(actual)}."
        )
    return len(actual)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, type=parse_month, help="Month to export (YYYY-MM).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="Upload the archive; otherwise perform a read-only dry run.")
    mode.add_argument("--verify-existing", action="store_true", help="Read an existing R2 partition and compare it with PostgreSQL without writing.")
    parser.add_argument("--overwrite", action="store_true", help="Allow replacing an existing monthly object; requires --write.")
    args = parser.parse_args()
    if args.overwrite and not args.write:
        parser.error("--overwrite requires --write")

    month = args.month
    end = next_month(month)
    factory = get_session_factory()
    with factory() as db:
        rows = list(db.scalars(
            select(ExternalPriceObservation)
            .where(
                ExternalPriceObservation.observed_on >= month,
                ExternalPriceObservation.observed_on < end,
            )
            .order_by(
                ExternalPriceObservation.scryfall_id,
                ExternalPriceObservation.vendor,
                ExternalPriceObservation.finish,
                ExternalPriceObservation.price_type,
                ExternalPriceObservation.currency,
                ExternalPriceObservation.observed_on,
            )
        ).all())

    if not rows:
        raise SystemExit(f"No external price observations found for {month:%Y-%m}; nothing exported.")
    summary = {
        "month": month.strftime("%Y-%m"),
        "rows": len(rows),
        "first_observed_on": min(row.observed_on for row in rows).isoformat(),
        "last_observed_on": max(row.observed_on for row in rows).isoformat(),
        "mode": "write" if args.write else ("verify_existing" if args.verify_existing else "dry_run"),
    }
    if args.verify_existing:
        archive = S3HistoricalPriceArchive.from_env()
        verified_rows = verify_archived_partition(archive, rows, month)
        summary.update({"read_back_verified": True,
        "verified_rows": verified_rows, "verified_rows": verified_rows})
        print(json.dumps(summary, indent=2))
        print("Existing R2 archive verified against PostgreSQL. No writes or deletions were performed.")
        return 0

    if not args.write:
        print(json.dumps(summary, indent=2))
        print("Dry run only. No object storage or database writes were performed.")
        return 0

    archive = S3HistoricalPriceArchive.from_env()
    key = archive.month_manifest_key(month)
    try:
        archive.client.head_object(Bucket=archive.bucket, Key=key)
        exists = True
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code in ("404", "NoSuchKey", "NotFound") or status == 404:
            exists = False
        else:
            raise
    if exists and not args.overwrite:
        raise SystemExit(
            f"Archive object already exists: {key}. Review it first; use --overwrite only if replacement is intentional."
        )

    manifest = archive.write_month_partition(month, rows)
    try:
        verified_rows = verify_archived_partition(archive, rows, month)
    except RuntimeError as exc:
        raise SystemExit(f"{exc} PostgreSQL was not changed.") from exc
    summary.update({
        "object_key": key,
        "compressed_sha256": manifest["sha256_shards"],
        "compressed_object_bytes": manifest["compressed_bytes"],
        "shards_written": manifest["shard_count"],
        "read_back_verified": True,
    })
    print(json.dumps(summary, indent=2))
    print("Archive verified. PostgreSQL source rows were left untouched.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
