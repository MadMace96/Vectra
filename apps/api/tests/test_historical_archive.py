import gzip
import hashlib
import json
import unittest
from unittest.mock import patch
from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

from app.historical_archive import S3HistoricalPriceArchive, archive_store_from_env
from scripts.archive_historical_prices import next_month, parse_month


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

    def test_month_partition_is_lossless_and_has_verifiable_manifest(self):
        manifest = self.archive.write_month_partition(date(2026, 7, 1), [self.row])
        writes = {call.kwargs["Key"]: call.kwargs["Body"] for call in self.client.put_object.call_args_list}
        key = self.archive.object_key(date(2026, 7, 1))
        compressed = writes[key]
        self.assertEqual(manifest["row_count"], 1)
        self.assertEqual(manifest["sha256_compressed"], hashlib.sha256(compressed).hexdigest())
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

    def test_reads_and_validates_archived_observations(self):
        raw = json.dumps({
            "scryfall_id": "printing-a", "vendor": "tcgplayer", "finish": "normal",
            "price_type": "retail", "currency": "USD", "observed_on": "2026-07-28",
            "raw_price": "12.340000", "provider": "cardbase",
            "captured_at": "2026-07-29T00:00:00+00:00",
        }).encode() + b"\n"
        compressed = gzip.compress(raw, mtime=0)
        manifest = {
            "format_version": 1,
            "object_key": self.archive.object_key(date(2026, 7, 1)),
            "row_count": 1,
            "sha256_compressed": hashlib.sha256(compressed).hexdigest(),
            "first_observed_on": "2026-07-28",
            "last_observed_on": "2026-07-28",
        }
        self.client.get_object.side_effect = [
            {"Body": BytesIO(compressed)},
            {"Body": BytesIO(json.dumps(manifest).encode())},
        ]
        rows = self.archive.read_observations(["printing-a"], date(2026, 7, 1), date(2026, 7, 31))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].raw_price, Decimal("12.340000"))
        self.assertEqual(rows[0].observed_on, date(2026, 7, 28))



    def test_rejects_duplicate_natural_keys_in_a_partition(self):
        with self.assertRaises(ValueError):
            self.archive.write_month_partition(date(2026, 7, 1), [self.row, self.row])

    def test_rejects_manifest_date_range_mismatch(self):
        raw = json.dumps({
            "scryfall_id": "printing-a", "vendor": "tcgplayer", "finish": "normal",
            "price_type": "retail", "currency": "USD", "observed_on": "2026-07-28",
            "raw_price": "12.340000", "provider": "cardbase",
            "captured_at": "2026-07-29T00:00:00+00:00",
        }).encode() + b"\n"
        compressed = gzip.compress(raw, mtime=0)
        manifest = {
            "format_version": 1,
            "object_key": self.archive.object_key(date(2026, 7, 1)),
            "row_count": 1,
            "sha256_compressed": hashlib.sha256(compressed).hexdigest(),
            "first_observed_on": "2026-07-27",
            "last_observed_on": "2026-07-28",
        }
        self.client.get_object.side_effect = [
            {"Body": BytesIO(compressed)},
            {"Body": BytesIO(json.dumps(manifest).encode())},
        ]
        with self.assertRaisesRegex(ValueError, "date-range mismatch"):
            self.archive.read_observations(["printing-a"], date(2026, 7, 1), date(2026, 7, 31))


    def test_exporter_month_parser_and_year_rollover(self):
        self.assertEqual(parse_month("2026-12"), date(2026, 12, 1))
        self.assertEqual(next_month(date(2026, 12, 1)), date(2027, 1, 1))
        with self.assertRaises(Exception):
            parse_month("2026-13")

    def test_archive_reader_skips_when_feature_flag_is_disabled(self):
        with patch.dict("os.environ", {"HISTORICAL_ARCHIVE_ENABLED": "false"}, clear=True):
            self.assertIsNone(archive_store_from_env())

    def test_disabled_by_default_without_environment_configuration(self):
        with unittest.mock.patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(archive_store_from_env())


if __name__ == "__main__":
    unittest.main()
