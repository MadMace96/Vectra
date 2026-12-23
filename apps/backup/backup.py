"""Create and verify a full PostgreSQL backup in private S3-compatible storage.

This job is intentionally non-destructive: it never deletes database rows or
objects. Every run writes a uniquely named dump, verifies it from storage, and
publishes its manifest last.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from uuid import uuid4
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import boto3
from botocore.config import Config


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Required environment variable {name} is missing.")
    return value


def pgpass_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace(":", "\\:")


def database_connection() -> tuple[dict[str, str], str]:
    raw = required_env("DATABASE_URL")
    parsed = urlparse(raw)
    if parsed.scheme not in ("postgres", "postgresql", "postgresql+psycopg"):
        raise RuntimeError("DATABASE_URL must be a PostgreSQL connection URL.")
    if not parsed.hostname or not parsed.username or not parsed.path.strip("/"):
        raise RuntimeError("DATABASE_URL is missing its host, username, or database name.")

    query = parse_qs(parsed.query)
    values = {
        "host": parsed.hostname,
        "port": str(parsed.port or 5432),
        "user": unquote(parsed.username),
        "password": unquote(parsed.password or ""),
        "dbname": unquote(parsed.path.lstrip("/")),
        "sslmode": query.get("sslmode", ["prefer"])[0],
    }
    if any("\n" in value or "\r" in value or "\x00" in value for value in values.values()):
        raise RuntimeError("DATABASE_URL contains an unsupported control character.")
    return values, values["dbname"]


def sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def make_s3_client():
    return boto3.client(
        "s3",
        endpoint_url=required_env("BACKUP_ENDPOINT_URL"),
        aws_access_key_id=required_env("BACKUP_ACCESS_KEY_ID"),
        aws_secret_access_key=required_env("BACKUP_SECRET_ACCESS_KEY"),
        region_name=os.getenv("BACKUP_REGION", "auto"),
        config=Config(signature_version="s3v4", retries={"max_attempts": 5, "mode": "standard"}),
    )


def verify_uploaded_object(
    client, bucket: str, key: str, expected_sha: str, expected_size: int,
    restore_path: Path | None = None,
) -> None:
    head = client.head_object(Bucket=bucket, Key=key)
    if int(head.get("ContentLength", -1)) != expected_size:
        raise RuntimeError("Uploaded backup size does not match the local dump.")

    response = client.get_object(Bucket=bucket, Key=key)
    digest = hashlib.sha256()
    actual_size = 0
    body = response["Body"]
    output = restore_path.open("wb") if restore_path else None
    try:
        for chunk in iter(lambda: body.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
            actual_size += len(chunk)
            if output:
                output.write(chunk)
    finally:
        body.close()
        if output:
            output.close()

    if actual_size != expected_size or digest.hexdigest() != expected_sha:
        raise RuntimeError("R2 read-back checksum verification failed; manifest was not published.")


def restore_test_dump(dump_path: Path, directory: Path) -> dict[str, int]:
    """Restore the exact R2 read-back dump into an isolated local PostgreSQL cluster."""
    data_dir = directory / "restore-data"
    socket_dir = directory / "restore-socket"
    data_dir.mkdir()
    socket_dir.mkdir(mode=0o700)
    port = "55439"
    started = False

    def run_checked(command: list[str], label: str) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(command, text=True, capture_output=True, check=False)
        if result.returncode:
            detail = (result.stderr or result.stdout)[-3000:]
            raise RuntimeError(f"Isolated restore {label} failed (exit {result.returncode}): {detail}")
        return result

    try:
        run_checked(
            ["initdb", "-D", str(data_dir), "--username=postgres",
             "--auth-local=trust", "--auth-host=reject", "--no-instructions"],
            "initialization",
        )
        run_checked(
            ["pg_ctl", "-D", str(data_dir), "-o",
             f"-F -c listen_addresses='' -c unix_socket_directories='{socket_dir}' -c port={port}",
             "-w", "start"],
            "server startup",
        )
        started = True
        run_checked(
            ["createdb", "-h", str(socket_dir), "-p", port, "-U", "postgres", "vectra_restore_test"],
            "database creation",
        )
        run_checked(
            ["pg_restore", "--exit-on-error", "--single-transaction", "--no-owner",
             "--no-privileges", "-h", str(socket_dir), "-p", port, "-U", "postgres",
             "--dbname", "vectra_restore_test", str(dump_path)],
            "pg_restore",
        )
        smoke = run_checked(
            ["psql", "-X", "-A", "-t", "-F", "|", "-h", str(socket_dir), "-p", port,
             "-U", "postgres", "-d", "vectra_restore_test", "-c",
             "SELECT (SELECT count(*) FROM pg_catalog.pg_tables WHERE schemaname='public'), "
             "(SELECT count(*) FROM public.external_price_observations), "
             "(SELECT count(*) FROM public.tracked_printings)"],
            "smoke query",
        )
        values = smoke.stdout.strip().split("|")
        if len(values) != 3:
            raise RuntimeError("Isolated restore smoke query returned an unexpected result.")
        table_count, observation_rows, tracked_printings = (int(value) for value in values)
        if table_count < 1 or observation_rows < 1 or tracked_printings < 1:
            raise RuntimeError("Isolated restore completed but key market-history tables were empty.")
        return {
            "public_table_count": table_count,
            "external_price_observation_rows": observation_rows,
            "tracked_printing_rows": tracked_printings,
        }
    finally:
        if started:
            subprocess.run(
                ["pg_ctl", "-D", str(data_dir), "-m", "fast", "-w", "stop"],
                text=True, capture_output=True, check=False,
            )


def run() -> dict[str, object]:
    for executable in ("pg_dump", "pg_restore", "initdb", "pg_ctl", "createdb", "psql"):
        if not shutil.which(executable):
            raise RuntimeError(f"Required PostgreSQL utility {executable} is not installed.")

    connection, database_name = database_connection()
    bucket = required_env("BACKUP_BUCKET")
    client = make_s3_client()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    key = f"database-backups/{timestamp[:4]}/{timestamp[4:6]}/{timestamp[6:8]}/vectra-postgres-{timestamp}-{uuid4().hex[:8]}.dump"
    manifest_key = key + ".manifest.json"

    with tempfile.TemporaryDirectory(prefix="vectra-db-backup-") as temporary:
        directory = Path(temporary)
        dump_path = directory / "database.dump"
        passfile = directory / "pgpass"
        passfile.write_text(
            ":".join(
                pgpass_escape(connection[field])
                for field in ("host", "port", "dbname", "user", "password")
            ) + "\n",
            encoding="utf-8",
        )
        passfile.chmod(0o600)

        env = os.environ.copy()
        env.update({
            "PGPASSFILE": str(passfile),
            "PGSSLMODE": connection["sslmode"],
            "PGCONNECT_TIMEOUT": "20",
        })
        command = [
            "pg_dump", "--no-password", "--format=custom", "--compress=6",
            "--no-owner", "--no-privileges",
            "--host", connection["host"],
            "--port", connection["port"],
            "--username", connection["user"],
            "--dbname", connection["dbname"],
            "--file", str(dump_path),
        ]
        result = subprocess.run(command, env=env, text=True, capture_output=True, check=False)
        if result.returncode:
            # PostgreSQL diagnostics are useful, but never echo connection strings.
            raise RuntimeError(f"pg_dump failed (exit {result.returncode}): {result.stderr[-4000:]}")

        if not dump_path.is_file() or dump_path.stat().st_size == 0:
            raise RuntimeError("pg_dump completed without producing a non-empty backup.")

        listing = subprocess.run(
            ["pg_restore", "--list", str(dump_path)],
            text=True, capture_output=True, check=False,
        )
        if listing.returncode or not listing.stdout.strip():
            raise RuntimeError(f"pg_restore could not inspect the dump: {listing.stderr[-2000:]}")

        checksum, size = sha256_file(dump_path)
        pg_dump_version = subprocess.run(
            ["pg_dump", "--version"], text=True, capture_output=True, check=True
        ).stdout.strip()

        client.upload_file(
            str(dump_path), bucket, key,
            ExtraArgs={"ContentType": "application/vnd.postgresql"},
        )
        readback_path = directory / "r2-readback.dump"
        verify_uploaded_object(client, bucket, key, checksum, size, restore_path=readback_path)
        restore_result = restore_test_dump(readback_path, directory)

        manifest = {
            "format": "postgresql-custom",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "database": database_name,
            "object_key": key,
            "bytes": size,
            "sha256": checksum,
            "pg_dump_version": pg_dump_version,
            "read_back_verified": True,
            "restore_tested": True,
            "restore_test": restore_result,
        }
        client.put_object(
            Bucket=bucket,
            Key=manifest_key,
            Body=json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8"),
            ContentType="application/json",
        )

    return {
        "status": "success",
        "object_key": key,
        "manifest_key": manifest_key,
        "bytes": size,
        "sha256": checksum,
        "read_back_verified": True,
        "restore_tested": True,
        "restore_test": restore_result,
    }


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
