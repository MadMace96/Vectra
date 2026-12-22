import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from app.main import should_run_daily_ingestion


class DailyIngestionScheduleTests(unittest.TestCase):
    def test_waits_until_317_pm_eastern(self):
        before = datetime(2026, 12, 22, 20, 16, tzinfo=timezone.utc)
        at_schedule = datetime(2026, 12, 22, 20, 17, tzinfo=timezone.utc)
        self.assertFalse(should_run_daily_ingestion(None, before))
        self.assertTrue(should_run_daily_ingestion(None, at_schedule))

    def test_schedule_tracks_daylight_saving_time(self):
        before = datetime(2026, 7, 22, 19, 16, tzinfo=timezone.utc)
        at_schedule = datetime(2026, 7, 22, 19, 17, tzinfo=timezone.utc)
        self.assertFalse(should_run_daily_ingestion(None, before))
        self.assertTrue(should_run_daily_ingestion(None, at_schedule))

    def test_completed_run_prevents_duplicate_daily_ingestion(self):
        now = datetime(2026, 12, 22, 22, 0, tzinfo=timezone.utc)
        latest = SimpleNamespace(
            started_at=datetime(2026, 12, 22, 20, 17, tzinfo=timezone.utc),
            finished_at=datetime(2026, 12, 22, 20, 18, tzinfo=timezone.utc),
            status="completed",
        )
        self.assertFalse(should_run_daily_ingestion(latest, now))

    def test_recent_running_job_is_not_duplicated_but_stale_job_is_retried(self):
        now = datetime(2026, 12, 22, 21, 0, tzinfo=timezone.utc)
        recent = SimpleNamespace(
            started_at=datetime(2026, 12, 22, 20, 50, tzinfo=timezone.utc),
            finished_at=None,
            status="running",
        )
        stale = SimpleNamespace(
            started_at=datetime(2026, 12, 22, 20, 17, tzinfo=timezone.utc),
            finished_at=None,
            status="running",
        )
        self.assertFalse(should_run_daily_ingestion(recent, now))
        self.assertTrue(should_run_daily_ingestion(stale, now))

    def test_failed_job_retries_only_after_cooldown(self):
        recent_failure = SimpleNamespace(
            started_at=datetime(2026, 12, 22, 20, 17, tzinfo=timezone.utc),
            finished_at=datetime(2026, 12, 22, 20, 55, tzinfo=timezone.utc),
            status="failed",
        )
        now = datetime(2026, 12, 22, 21, 0, tzinfo=timezone.utc)
        later = datetime(2026, 12, 22, 21, 11, tzinfo=timezone.utc)
        self.assertFalse(should_run_daily_ingestion(recent_failure, now))
        self.assertTrue(should_run_daily_ingestion(recent_failure, later))


if __name__ == "__main__":
    unittest.main()
