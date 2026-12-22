import asyncio
import unittest
from unittest.mock import patch

from app.main import startup


class ApiStartupTests(unittest.TestCase):
    def test_startup_initializes_database_without_starting_daily_ingestion(self):
        with patch("app.main.initialize_database") as initialize:
            with patch("app.main.asyncio.create_task") as create_task:
                asyncio.run(startup())

        initialize.assert_called_once_with()
        create_task.assert_not_called()


if __name__ == "__main__":
    unittest.main()
