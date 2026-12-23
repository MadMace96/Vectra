import hashlib
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from backup import database_connection, pgpass_escape, sha256_file, verify_uploaded_object


class BackupUtilityTests(unittest.TestCase):
    def test_parses_railway_postgres_url_and_decodes_credentials(self):
        with patch.dict(
            os.environ,
            {"DATABASE_URL": "postgresql://vectra:p%3Ass%40word@db.internal:5432/vectra?sslmode=require"},
            clear=True,
        ):
            connection, database = database_connection()

        self.assertEqual(database, "vectra")
        self.assertEqual(connection["host"], "db.internal")
        self.assertEqual(connection["port"], "5432")
        self.assertEqual(connection["user"], "vectra")
        self.assertEqual(connection["password"], "p:ss@word")
        self.assertEqual(connection["sslmode"], "require")

    def test_rejects_missing_database_url(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "DATABASE_URL"):
                database_connection()

    def test_rejects_non_postgres_url(self):
        with patch.dict(os.environ, {"DATABASE_URL": "mysql://user:pass@host/db"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "PostgreSQL"):
                database_connection()

    def test_pgpass_escapes_colons_and_backslashes(self):
        self.assertEqual(pgpass_escape(r"abc:def\\ghi"), r"abc\\:def\\\\ghi")

    def test_sha256_file_returns_digest_and_size(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "backup.dump"
            path.write_bytes(b"vectra-backup")
            digest, size = sha256_file(path)

        self.assertEqual(digest, hashlib.sha256(b"vectra-backup").hexdigest())
        self.assertEqual(size, len(b"vectra-backup"))

    def test_r2_readback_verification_checks_size_and_checksum(self):
        payload = b"verified-backup"
        client = unittest.mock.Mock()
        client.head_object.return_value = {"ContentLength": len(payload)}
        client.get_object.return_value = {"Body": BytesIO(payload)}

        verify_uploaded_object(
            client, "vectra", "database-backups/test.dump",
            hashlib.sha256(payload).hexdigest(), len(payload),
        )
        client.head_object.assert_called_once_with(
            Bucket="vectra", Key="database-backups/test.dump"
        )
        client.get_object.assert_called_once_with(
            Bucket="vectra", Key="database-backups/test.dump"
        )

    def test_r2_readback_rejects_checksum_mismatch(self):
        payload = b"wrong-backup"
        client = unittest.mock.Mock()
        client.head_object.return_value = {"ContentLength": len(payload)}
        client.get_object.return_value = {"Body": BytesIO(payload)}

        with self.assertRaisesRegex(RuntimeError, "checksum"):
            verify_uploaded_object(client, "vectra", "backup.dump", "0" * 64, len(payload))


if __name__ == "__main__":
    unittest.main()
