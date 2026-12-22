import asyncio
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base
from app.cardbase import MTGJSONPricePoint, _RequestPacer, _acquire_cardbase_worker_lease, _import_batch, _as_date, _as_decimal, _has_recent_worker_activity, _heartbeat_cardbase_worker_lease, _progress_summary, _release_cardbase_worker_lease, _run_full_import, _select_candidate_refresh_scope, _select_independent_refresh_scope, _select_mtgjson_refresh_scope, _upsert_mtgjson_points, _upsert_series, cardbase_job_scope
from app.models import CardbaseImportJob, CardbaseImportState, CardbaseWorkerLease, ExternalPriceObservation, PriceObservation, TrackedPrinting


class CardbaseHistoryTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.db.add(TrackedPrinting(
            scryfall_id="00000000-0000-0000-0000-000000000001",
            name="Test Card",
            active=True,
            scope="user",
        ))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()


    def _run_import_with_retry_results(self, retry_succeeds: bool):
        printing_id = "00000000-0000-0000-0000-000000000001"
        now = datetime.now(timezone.utc)
        job = CardbaseImportJob(status="running", days=183, started_at=now)
        self.db.add(job)
        self.db.add(CardbaseImportState(
            scryfall_id=printing_id, status="failed", attempted_at=now,
            error_message="temporary network failure",
        ))
        self.db.commit()
        job_id = job.id
        owner_token = "test-cardbase-owner"
        self.assertTrue(_acquire_cardbase_worker_lease(self.db, owner_token, job_id))
        self.db.commit()
        factory = sessionmaker(bind=self.engine)
        calls = []

        async def fake_import(db, limit, days, retry_failed):
            calls.append(retry_failed)
            if not retry_failed:
                return {"attempted": 0, "failed": 0, "points_processed": 0, "status": "complete"}
            state = db.get(CardbaseImportState, printing_id)
            if retry_succeeds:
                state.status = "completed"
                state.error_message = None
                db.commit()
                return {"attempted": 1, "failed": 0, "points_processed": 3, "status": "completed"}
            state.status = "failed"
            state.error_message = "still failing"
            db.commit()
            return {"attempted": 1, "failed": 1, "points_processed": 0, "status": "partial"}

        with patch("app.cardbase.get_session_factory", return_value=factory), patch(
            "app.cardbase._import_batch", side_effect=fake_import
        ):
            asyncio.run(_run_full_import(job_id, 183, owner_token))

        self.db.expire_all()
        saved_job = self.db.get(CardbaseImportJob, job_id)
        return saved_job, calls

    def test_full_import_retries_transient_failures_and_clears_final_error_count(self):
        job, calls = self._run_import_with_retry_results(retry_succeeds=True)
        self.assertEqual(calls, [False, True, False])
        self.assertEqual(job.status, "completed")
        self.assertEqual(job.failed_printings, 0)
        self.assertEqual(job.imported_points, 3)

    def test_full_import_keeps_unresolved_failures_after_one_retry(self):
        job, calls = self._run_import_with_retry_results(retry_succeeds=False)
        self.assertEqual(calls, [False, True, False])
        self.assertEqual(job.status, "completed_with_errors")
        self.assertEqual(job.failed_printings, 1)

    def test_mtgjson_upsert_replaces_same_tcgplayer_day_and_marks_provider(self):
        printing_id = "00000000-0000-0000-0000-000000000001"
        observed_on = date.today() - timedelta(days=1)
        self.db.add(ExternalPriceObservation(
            scryfall_id=printing_id, vendor="tcgplayer", finish="normal",
            price_type="retail", currency="USD", observed_on=observed_on,
            raw_price=Decimal("1250"), provider="cardbase",
        ))
        self.db.commit()

        points = [MTGJSONPricePoint(
            scryfall_id=printing_id, finish="normal", observed_on=observed_on,
            price=Decimal("12.50"),
        )]
        self.assertEqual(_upsert_mtgjson_points(self.db, points), 1)
        self.db.commit()
        row = self.db.scalar(select(ExternalPriceObservation))
        self.assertEqual(row.raw_price, Decimal("12.50"))
        self.assertEqual(row.provider, "mtgjson")
        self.assertEqual(row.vendor, "tcgplayer")
        self.assertEqual(row.currency, "USD")

    def test_cardbase_job_scope_returns_only_saved_printings_in_scope_order(self):
        first = "00000000-0000-0000-0000-000000000011"
        second = "00000000-0000-0000-0000-000000000012"
        self.db.add_all([
            TrackedPrinting(scryfall_id=first, name="First", set_code="tst", collector_number="1"),
            TrackedPrinting(scryfall_id=second, name="Second", set_code="tst", collector_number="2"),
        ])
        job = CardbaseImportJob(status="completed", days=180, scope_ids=[second, first])
        self.db.add(job)
        self.db.commit()

        result = cardbase_job_scope(job.id, self.db)
        self.assertEqual([item["scryfall_id"] for item in result["printings"]], [second, first])
        self.assertEqual(result["printings"][0]["set_code"], "tst")
        self.assertEqual(result["printings"][0]["collector_number"], "2")

    def test_mtgjson_scope_prefers_market_universe_before_user_collection(self):
        today = date.today()
        now = datetime.now(timezone.utc)
        user_id = "00000000-0000-0000-0000-000000000002"
        market_id = "00000000-0000-0000-0000-000000000003"
        self.db.add_all([
            TrackedPrinting(scryfall_id=user_id, name="User High Interest", active=True, scope="user"),
            TrackedPrinting(scryfall_id=market_id, name="Market High Price", active=True, scope="market"),
            PriceObservation(
                scryfall_id="00000000-0000-0000-0000-000000000001",
                observed_on=today, captured_at=now, market_usd=Decimal("100.00"),
            ),
            PriceObservation(
                scryfall_id=user_id, observed_on=today, captured_at=now,
                market_usd=Decimal("50.00"),
            ),
            PriceObservation(
                scryfall_id=market_id, observed_on=today, captured_at=now,
                market_usd=Decimal("200.00"),
            ),
            ExternalPriceObservation(
                scryfall_id="00000000-0000-0000-0000-000000000001",
                vendor="tcgplayer", finish="normal", price_type="retail", currency="USD",
                observed_on=today - timedelta(days=1), raw_price=Decimal("100.00"), provider="mtgjson",
            ),
        ])
        self.db.commit()

        scope = _select_mtgjson_refresh_scope(self.db, limit=2, today=today)
        self.assertEqual([item["scryfall_id"] for item in scope], [market_id, user_id])
        self.assertEqual(scope[0]["scope"], "market")
        self.assertEqual(scope[1]["scope"], "user")

    def test_mtgjson_scope_round_robins_market_price_tiers(self):
        today = date.today()
        now = datetime.now(timezone.utc)
        candidates = [
            ("00000000-0000-0000-0000-000000000011", "Market Penny", Decimal("0.50")),
            ("00000000-0000-0000-0000-000000000012", "Market Budget", Decimal("2.50")),
            ("00000000-0000-0000-0000-000000000013", "Market Mid", Decimal("10.00")),
            ("00000000-0000-0000-0000-000000000014", "Market Premium", Decimal("100.00")),
            ("00000000-0000-0000-0000-000000000015", "Market Premium Two", Decimal("90.00")),
        ]
        for printing_id, name, price in candidates:
            self.db.add(TrackedPrinting(
                scryfall_id=printing_id, name=name, active=True, scope="market",
            ))
            self.db.add(PriceObservation(
                scryfall_id=printing_id, observed_on=today, captured_at=now,
                market_usd=price,
            ))
        self.db.commit()

        scope = _select_mtgjson_refresh_scope(self.db, limit=4, today=today)
        self.assertEqual(
            [item["scryfall_id"] for item in scope],
            [candidates[0][0], candidates[1][0], candidates[2][0], candidates[3][0]],
        )

    def test_provider_values_are_preserved_without_guessing_scale(self):
        series = [{
            "vendor": "cardkingdom",
            "finish": "normal",
            "price_type": "buylist",
            "currency": "USD",
            "points": [["2026-07-28", 1500]],
        }]
        inserted, updated = _upsert_series(
            self.db,
            "00000000-0000-0000-0000-000000000001",
            series,
            date(2026, 7, 1),
        )
        row = self.db.scalar(select(ExternalPriceObservation))
        self.assertEqual((inserted, updated), (1, 0))
        self.assertEqual(row.raw_price, Decimal("1500"))
        self.assertEqual(row.currency, "USD")
        self.assertEqual(row.vendor, "cardkingdom")

    def test_reimport_is_idempotent_and_updates_existing_point(self):
        series = [{
            "vendor": "tcgplayer",
            "finish": "normal",
            "price_type": "retail",
            "currency": "USD",
            "points": [["2026-07-28", 12.5]],
        }]
        args = (self.db, "00000000-0000-0000-0000-000000000001", series, date(2026, 7, 1))
        self.assertEqual(_upsert_series(*args), (1, 0))
        series[0]["points"][0][1] = 13.25
        self.assertEqual(_upsert_series(*args), (0, 1))
        rows = list(self.db.scalars(select(ExternalPriceObservation)).all())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].raw_price, Decimal("13.25"))

    def test_series_upsert_uses_one_existing_row_query_for_many_points(self):
        statements = []

        def capture_select(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture_select)
        try:
            series = [{
                "vendor": "tcgplayer", "finish": "normal",
                "price_type": "retail", "currency": "USD",
                "points": [
                    ["2026-07-28", 12.5],
                    ["2026-07-29", 12.75],
                    ["2026-07-30", 13.0],
                ],
            }]
            inserted, updated = _upsert_series(
                self.db, "00000000-0000-0000-0000-000000000001",
                series, date(2026, 7, 1),
            )
        finally:
            event.remove(self.engine, "before_cursor_execute", capture_select)

        self.assertEqual((inserted, updated), (3, 0))
        self.assertEqual(len(statements), 1)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(ExternalPriceObservation)), 3)

    def test_duplicate_points_in_one_payload_resolve_to_one_row(self):
        series = [{
            "vendor": "tcgplayer", "finish": "normal",
            "price_type": "retail", "currency": "USD",
            "points": [["2026-07-28", 12.5], ["2026-07-28", 13.0]],
        }]
        inserted, updated = _upsert_series(
            self.db, "00000000-0000-0000-0000-000000000001",
            series, date(2026, 7, 1),
        )
        rows = list(self.db.scalars(select(ExternalPriceObservation)).all())
        self.assertEqual((inserted, updated), (1, 1))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].raw_price, Decimal("13.0"))

    def test_cutoff_and_malformed_values_are_filtered(self):
        series = [{
            "vendor": "cardmarket",
            "finish": "foil",
            "price_type": "retail",
            "currency": "EUR",
            "points": [
                ["2026-06-01", 100],
                ["2026-07-01", "not-a-price"],
                ["2026-07-02", 120],
            ],
        }]
        inserted, updated = _upsert_series(
            self.db,
            "00000000-0000-0000-0000-000000000001",
            series,
            date(2026, 7, 1),
        )
        self.assertEqual((inserted, updated), (1, 0))
        rows = list(self.db.scalars(select(ExternalPriceObservation)).all())
        self.assertEqual(rows[0].observed_on, date(2026, 7, 2))

    def test_explicit_candidate_batch_refreshes_previously_completed_printing(self):
        printing_id = "00000000-0000-0000-0000-000000000123"
        now = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
        self.db.add(TrackedPrinting(
            scryfall_id=printing_id, name="Candidate Card", set_code="tst",
            collector_number="1", last_seen_at=now,
        ))
        self.db.add(CardbaseImportState(
            scryfall_id=printing_id, status="completed",
            attempted_at=now - timedelta(days=30),
            imported_at=now - timedelta(days=30),
        ))
        self.db.commit()

        payload = {
            "data": {
                "scryfall_id": printing_id,
                "series": [{
                    "vendor": "tcgplayer", "finish": "normal",
                    "price_type": "retail", "currency": "USD",
                    "points": [["2026-12-21", 12.5]],
                }],
            },
            "meta": {"history_begins": "2026-12-21", "as_of": "2026-12-21"},
        }
        response = SimpleNamespace(
            status_code=200, headers={},
            raise_for_status=lambda: None,
            json=lambda: payload,
        )
        with patch("app.cardbase._cardbase_headers", return_value={}), patch(
            "app.cardbase._fetch_cardbase_response", new=AsyncMock(return_value=response)
        ):
            result = asyncio.run(_import_batch(
                self.db, 1, 180, False, printing_ids=[printing_id]
            ))

        state = self.db.get(CardbaseImportState, printing_id)
        self.assertEqual(result["attempted"], 1)
        self.assertEqual(result["completed"], 1)
        self.assertEqual(state.status, "completed")
        self.assertGreater(state.imported_at.replace(tzinfo=timezone.utc), now - timedelta(days=30))
        self.assertEqual(self.db.scalar(select(func.count()).select_from(ExternalPriceObservation)), 1)

    def test_independent_refresh_scope_prioritizes_user_printings_and_skips_recent_attempts(self):
        now = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
        self.db.get(TrackedPrinting, "00000000-0000-0000-0000-000000000001").active = False
        user_old = "00000000-0000-0000-0000-000000000101"
        market_old = "00000000-0000-0000-0000-000000000102"
        user_recent = "00000000-0000-0000-0000-000000000103"
        self.db.add_all([
            TrackedPrinting(scryfall_id=user_old, name="User Old", scope="user", last_seen_at=now),
            TrackedPrinting(scryfall_id=market_old, name="Market Old", scope="market", last_seen_at=now),
            TrackedPrinting(scryfall_id=user_recent, name="User Recent", scope="user", last_seen_at=now),
        ])
        self.db.add_all([
            CardbaseImportState(
                scryfall_id=user_old, status="completed",
                attempted_at=now - timedelta(days=30), imported_at=now - timedelta(days=30),
            ),
            CardbaseImportState(
                scryfall_id=market_old, status="completed",
                attempted_at=now - timedelta(days=60), imported_at=now - timedelta(days=60),
            ),
            CardbaseImportState(
                scryfall_id=user_recent, status="completed",
                attempted_at=now - timedelta(days=1), imported_at=now - timedelta(days=1),
            ),
        ])
        self.db.commit()

        selected = _select_independent_refresh_scope(self.db, now=now, limit=2)
        self.assertEqual(selected, [user_old, market_old])
        self.assertNotIn(user_recent, selected)

    def test_candidate_refresh_scope_is_balanced_bounded_and_skips_recently_refreshed(self):
        now = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
        self.db.add_all([
            CardbaseImportState(
                scryfall_id="up-0", status="completed",
                attempted_at=now - timedelta(days=1),
                imported_at=now - timedelta(days=1),
            ),
            CardbaseImportState(
                scryfall_id="down-0", status="completed",
                attempted_at=now - timedelta(days=1),
                imported_at=now - timedelta(days=1),
            ),
        ])
        self.db.commit()
        signals = []
        for index in range(8):
            signals.append({
                "printing_id": f"up-{index}", "opportunity_direction": "upside",
                "impact_score": 20 - index, "confidence_pct": 60,
            })
            signals.append({
                "printing_id": f"down-{index}", "opportunity_direction": "downside",
                "impact_score": 20 - index, "confidence_pct": 60,
            })

        ids, upside, downside = _select_candidate_refresh_scope(self.db, signals, now=now)
        self.assertEqual(len(ids), 10)
        self.assertEqual(upside, 5)
        self.assertEqual(downside, 5)
        self.assertNotIn("up-0", ids)
        self.assertNotIn("down-0", ids)

    def test_database_worker_lease_is_exclusive_and_fenced(self):
        now = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
        job = CardbaseImportJob(status="running", days=183, started_at=now)
        self.db.add(job)
        self.db.commit()

        self.assertTrue(_acquire_cardbase_worker_lease(self.db, "owner-a", job.id, now))
        self.db.commit()
        self.assertFalse(_acquire_cardbase_worker_lease(
            self.db, "owner-b", job.id, now + timedelta(seconds=30)
        ))
        lease = self.db.get(CardbaseWorkerLease, "cardbase-import")
        self.assertEqual(lease.owner_token, "owner-a")

        lease.expires_at = now - timedelta(seconds=1)
        self.db.commit()
        self.assertTrue(_acquire_cardbase_worker_lease(
            self.db, "owner-b", job.id, now + timedelta(seconds=60)
        ))
        self.db.commit()

        self.assertFalse(_heartbeat_cardbase_worker_lease(
            self.db, "owner-a", job.id, now + timedelta(seconds=61)
        ))
        self.assertFalse(_release_cardbase_worker_lease(
            self.db, "owner-a", job.id, now + timedelta(seconds=61)
        ))
        self.assertTrue(_heartbeat_cardbase_worker_lease(
            self.db, "owner-b", job.id, now + timedelta(seconds=61)
        ))
        self.db.commit()
        self.db.refresh(lease)
        self.assertEqual(lease.owner_token, "owner-b")

    def test_worker_lease_uses_recent_database_checkpoint_across_replicas(self):
        now = datetime.now(timezone.utc)
        job = SimpleNamespace(status="running", started_at=now - timedelta(minutes=5))
        latest_state = SimpleNamespace(attempted_at=now - timedelta(seconds=45))
        self.assertTrue(_has_recent_worker_activity(job, latest_state, now=now))

    def test_worker_lease_marks_stale_or_completed_jobs_inactive(self):
        now = datetime.now(timezone.utc)
        stale_job = SimpleNamespace(status="running", started_at=now - timedelta(minutes=5))
        stale_state = SimpleNamespace(attempted_at=now - timedelta(minutes=3))
        completed_job = SimpleNamespace(status="completed", started_at=now - timedelta(seconds=10))
        recent_state = SimpleNamespace(attempted_at=now - timedelta(seconds=5))
        self.assertFalse(_has_recent_worker_activity(stale_job, stale_state, now=now))
        self.assertFalse(_has_recent_worker_activity(completed_job, recent_state, now=now))

    def test_concurrent_request_pacer_preserves_minimum_start_interval(self):
        async def collect_start_times():
            pacer = _RequestPacer(0.01)
            loop = asyncio.get_running_loop()
            starts = []

            async def acquire_turn():
                await pacer.wait_turn()
                starts.append(loop.time())

            await asyncio.gather(*(acquire_turn() for _ in range(4)))
            return starts

        starts = asyncio.run(collect_start_times())
        gaps = [later - earlier for earlier, later in zip(starts, starts[1:])]
        self.assertEqual(len(starts), 4)
        self.assertTrue(all(gap >= 0.008 for gap in gaps), gaps)

    def test_safe_parsers_reject_invalid_values(self):
        self.assertEqual(_as_date("2026-07-28T00:00:00Z"), date(2026, 7, 28))
        self.assertIsNone(_as_date("not-a-date"))
        self.assertEqual(_as_decimal("1.2300"), Decimal("1.2300"))
        self.assertIsNone(_as_decimal(float("nan")))
        self.assertIsNone(_as_decimal(-1))

    def test_history_coverage_reports_windows_and_excludes_ineligible_series(self):
        from app.cardbase import _history_coverage

        printing_id = "00000000-0000-0000-0000-000000000001"
        today = date(2026, 12, 22)
        self.db.add_all([
            ExternalPriceObservation(
                scryfall_id=printing_id, vendor="tcgplayer", finish="normal",
                price_type="retail", currency="USD", observed_on=today - timedelta(days=5),
                raw_price=Decimal("12.50"),
            ),
            ExternalPriceObservation(
                scryfall_id=printing_id, vendor="tcgplayer", finish="foil",
                price_type="retail", currency="USD", observed_on=today - timedelta(days=45),
                raw_price=Decimal("25.00"),
            ),
            ExternalPriceObservation(
                scryfall_id=printing_id, vendor="cardmarket", finish="normal",
                price_type="retail", currency="EUR", observed_on=today - timedelta(days=2),
                raw_price=Decimal("11.00"),
            ),
            ExternalPriceObservation(
                scryfall_id=printing_id, vendor="tcgplayer", finish="normal",
                price_type="buylist", currency="USD", observed_on=today - timedelta(days=1),
                raw_price=Decimal("8.00"),
            ),
        ])
        self.db.commit()

        coverage = _history_coverage(self.db, total=1, today=today)
        self.assertEqual(coverage["windows"]["30d"]["eligible_price_points"], 1)
        self.assertEqual(coverage["windows"]["30d"]["printings_with_history"], 1)
        self.assertEqual(coverage["windows"]["30d"]["coverage_percent"], 100.0)
        self.assertEqual(coverage["windows"]["90d"]["eligible_price_points"], 2)
        self.assertEqual(coverage["windows"]["180d"]["distinct_observation_dates"], 2)
        self.assertEqual(len(coverage["active_printing_series_breakdown"]), 4)

    def test_history_coverage_computes_all_windows_with_one_window_scan(self):
        from app.cardbase import _history_coverage

        statements = []

        def capture_select(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture_select)
        try:
            result = _history_coverage(self.db, total=1, today=date(2026, 12, 22))
        finally:
            event.remove(self.engine, "before_cursor_execute", capture_select)

        # One aggregate scan for the three windows, plus one series breakdown.
        self.assertEqual(len(statements), 2)
        self.assertEqual(set(result["windows"]), {"30d", "90d", "180d"})

    def test_history_coverage_handles_no_tracked_printings(self):
        from app.cardbase import _history_coverage

        coverage = _history_coverage(self.db, total=0, today=date(2026, 12, 22))
        self.assertEqual(coverage["windows"]["30d"]["coverage_percent"], 100.0)
        self.assertEqual(coverage["windows"]["180d"]["printings_without_history"], 0)

    def test_progress_summary_uses_only_active_printing_counts(self):
        progress = _progress_summary(
            10,
            {"completed": 4, "failed": 1, "running": 2, "pending": 1},
        )
        self.assertEqual(progress["tracked_printings"], 10)
        self.assertEqual(progress["processed_printings"], 5)
        self.assertEqual(progress["not_started_printings"], 2)
        self.assertEqual(progress["remaining_printings"], 6)
        self.assertEqual(progress["retryable_printings"], 6)
        self.assertEqual(progress["progress_percent"], 50.0)

    def test_progress_summary_handles_empty_and_zero_tracked_sets(self):
        empty = _progress_summary(0, {})
        self.assertEqual(empty["progress_percent"], 100.0)
        self.assertEqual(empty["not_started_printings"], 0)
        untouched = _progress_summary(7, {})
        self.assertEqual(untouched["not_started_printings"], 7)
        self.assertEqual(untouched["retryable_printings"], 7)
        self.assertEqual(untouched["progress_percent"], 0.0)


if __name__ == "__main__":
    unittest.main()
