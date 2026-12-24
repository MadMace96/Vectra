import gzip
import hashlib
import json
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.historical_archive import (
    ARCHIVE_FORMAT_VERSION,
    S3HistoricalPriceArchive,
    _shard_for_printing,
    archive_store_from_env,
)
from scripts.archive_historical_prices import next_month, parse_month, verify_archived_partition


class HistoricalArchiveTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.archive = S3HistoricalPriceArchive("vectra-history", self.client)
        self.row = SimpleNamespace(
            scryfall_id="printing-a", vendor="tcgplayer", finish="normal",
            price_type="retail", currency="USD", observed_on=date(2026, 7, 28),
            raw_price=Decimal("12.340000"), provider="cardbase",
            captured_at=datetime(2026, 7, 29, tzinfo=timezone.utc),
        )

    def _connect_written_objects_for_readback(self):
        objects = {
            call.kwargs["Key"]: call.kwargs["Body"]
            for call in self.client.put_object.call_args_list
        }

        def get_object(Bucket, Key):
            if Key not in objects:
                error = Exception("missing object")
                error.response = {
                    "ResponseMetadata": {"HTTPStatusCode": 404},
                    "Error": {"Code": "NoSuchKey"},
                }
                raise error
            return {"Body": BytesIO(objects[Key])}

        self.client.get_object.side_effect = get_object
        return objects

    def test_month_partition_is_lossless_and_publishes_commit_manifest_last(self):
        manifest = self.archive.write_month_partition(date(2026, 7, 1), [self.row])
        writes = self.client.put_object.call_args_list
        objects = {call.kwargs["Key"]: call.kwargs["Body"] for call in writes}
        self.assertEqual(manifest["format_version"], ARCHIVE_FORMAT_VERSION)
        self.assertEqual(manifest["row_count"], 1)
        self.assertEqual(manifest["shard_count"], 1)
        self.assertEqual(writes[-1].kwargs["Key"], self.archive.month_manifest_key(date(2026, 7, 1)))

        shard = manifest["shards"][0]
        compressed = objects[shard["object_key"]]
        self.assertEqual(shard["sha256_compressed"], hashlib.sha256(compressed).hexdigest())
        item = json.loads(gzip.decompress(compressed).decode().strip())
        self.assertEqual(item["raw_price"], "12.340000")
        self.assertEqual(item["currency"], "USD")
        self.assertEqual(item["finish"], "normal")

    def test_rejects_mixed_month_partition(self):
        with self.assertRaises(ValueError):
            self.archive.write_month_partition(date(2026, 7, 1), [
                self.row,
                SimpleNamespace(**{**vars(self.row), "observed_on": date(2026, 8, 1)}),
            ])

    def test_rejects_duplicate_natural_keys_in_a_partition(self):
        with self.assertRaises(ValueError):
            self.archive.write_month_partition(date(2026, 7, 1), [self.row, self.row])

    def test_reads_only_shards_needed_for_requested_printings(self):
        other_id = next(
            f"printing-{i}"
            for i in range(1000)
            if _shard_for_printing(f"printing-{i}") != _shard_for_printing("printing-a")
        )
        other = SimpleNamespace(**{**vars(self.row), "scryfall_id": other_id})
        self.archive.write_month_partition(date(2026, 7, 1), [self.row, other])
        objects = self._connect_written_objects_for_readback()

        rows = self.archive.read_observations(
            ["printing-a"], date(2026, 7, 1), date(2026, 7, 31)
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].scryfall_id, "printing-a")
        requested_keys = [call.kwargs["Key"] for call in self.client.get_object.call_args_list]
        self.assertEqual(len(requested_keys), 3)  # month index, one shard, one shard manifest
        month_manifest = json.loads(objects[self.archive.month_manifest_key(date(2026, 7, 1))])
        other_shard_key = next(
            entry["object_key"] for entry in month_manifest["shards"]
            if entry["shard"] == _shard_for_printing(other_id)
        )
        self.assertNotIn(other_shard_key, requested_keys)

    def test_rejects_manifest_checksum_mismatch(self):
        self.archive.write_month_partition(date(2026, 7, 1), [self.row])
        objects = self._connect_written_objects_for_readback()
        month_manifest = json.loads(objects[self.archive.month_manifest_key(date(2026, 7, 1))])
        shard = month_manifest["shards"][0]["object_key"]
        shard_manifest_key = shard + ".manifest.json"
        bad_manifest = json.loads(objects[shard_manifest_key])
        bad_manifest["sha256_compressed"] = "0" * 64
        objects[shard_manifest_key] = json.dumps(bad_manifest).encode()

        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            self.archive.read_observations(["printing-a"], date(2026, 7, 1), date(2026, 7, 31))

    def test_rejects_month_manifest_with_invalid_shard_index(self):
        self.archive.write_month_partition(date(2026, 7, 1), [self.row])
        objects = self._connect_written_objects_for_readback()
        key = self.archive.month_manifest_key(date(2026, 7, 1))
        manifest = json.loads(objects[key])
        manifest["shards"][0]["shard"] = 9999
        objects[key] = json.dumps(manifest).encode()

        with self.assertRaisesRegex(ValueError, "invalid entries"):
            self.archive.read_observations(["printing-a"], date(2026, 7, 1), date(2026, 7, 31))


    def test_rejects_month_manifest_count_mismatch(self):
        self.archive.write_month_partition(date(2026, 7, 1), [self.row])
        objects = self._connect_written_objects_for_readback()
        key = self.archive.month_manifest_key(date(2026, 7, 1))
        manifest = json.loads(objects[key])
        manifest["row_count"] = 2
        objects[key] = json.dumps(manifest).encode()

        with self.assertRaisesRegex(ValueError, "counts do not match"):
            self.archive.read_observations(["printing-a"], date(2026, 7, 1), date(2026, 7, 31))


    def test_overwrite_creates_new_immutable_version_and_updates_manifest_last(self):
        month = date(2026, 7, 1)
        first = self.archive.write_month_partition(month, [self.row])
        first_version = first["version_id"]
        self.client.put_object.reset_mock()
        second = self.archive.write_month_partition(month, [self.row])
        self.assertNotEqual(first_version, second["version_id"])
        self.assertNotEqual(first["shards"][0]["object_key"], second["shards"][0]["object_key"])
        self.assertEqual(
            self.client.put_object.call_args_list[-1].kwargs["Key"],
            self.archive.month_manifest_key(month),
        )

    def test_existing_archive_verification_is_read_only_and_lossless(self):
        archive = Mock()
        archive.read_observations.return_value = [
            SimpleNamespace(
                scryfall_id=self.row.scryfall_id,
                vendor=self.row.vendor,
                finish=self.row.finish,
                price_type=self.row.price_type,
                currency=self.row.currency,
                observed_on=self.row.observed_on,
                raw_price=self.row.raw_price,
                provider=self.row.provider,
                captured_at=self.row.captured_at,
            )
        ]
        verified = verify_archived_partition(archive, [self.row], date(2026, 7, 1))
        self.assertEqual(verified, 1)
        archive.read_observations.assert_called_once()
        archive.write_month_partition.assert_not_called()

    def test_existing_archive_verification_rejects_missing_or_changed_rows(self):
        archive = Mock()
        archive.read_observations.return_value = []
        with self.assertRaisesRegex(RuntimeError, "VERIFICATION FAILED"):
            verify_archived_partition(archive, [self.row], date(2026, 7, 1))
        archive.write_month_partition.assert_not_called()

    def test_existing_archive_verification_rejects_empty_source_partition(self):
        with self.assertRaisesRegex(ValueError, "No source rows"):
            verify_archived_partition(Mock(), [], date(2026, 7, 1))

    def test_exporter_month_parser_and_year_rollover(self):
        self.assertEqual(parse_month("2026-12"), date(2026, 12, 1))
        self.assertEqual(next_month(date(2026, 12, 1)), date(2027, 1, 1))
        with self.assertRaises(Exception):
            parse_month("2026-13")

    def test_archive_reader_skips_when_feature_flag_is_disabled(self):
        with patch.dict("os.environ", {"HISTORICAL_ARCHIVE_ENABLED": "false"}, clear=True):
            self.assertIsNone(archive_store_from_env())

    def test_disabled_by_default_without_environment_configuration(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(archive_store_from_env())


if __name__ == "__main__":
    unittest.main()
