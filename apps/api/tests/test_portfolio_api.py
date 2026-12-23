import os
import unittest
from decimal import Decimal
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models import TrackedPrinting, PriceObservation
from app.portfolio_models import PortfolioLot, StoreCreditEntry
from app.portfolio import router


class PortfolioApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)

        def override_get_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.token_patch = patch.dict(os.environ, {"VECTRA_API_TOKEN": "test-token"})
        self.token_patch.start()
        self.headers = {"X-Vectra-Token": "test-token"}

    def tearDown(self):
        self.token_patch.stop()
        self.engine.dispose()

    def test_token_is_required(self):
        response = self.client.get("/api/v1/portfolio/summary")
        self.assertEqual(response.status_code, 401)

    def test_credit_wallet_debits_on_credit_purchase_and_trade_in_adds_credit(self):
        self.client.post(
            "/api/v1/portfolio/store-credit/adjustments",
            headers=self.headers,
            json={"amount": "100.00", "description": "Opening balance"},
        )
        acquisition = self.client.post(
            "/api/v1/portfolio/lots",
            headers=self.headers,
            json={
                "card_name": "Test Card", "quantity": 4,
                "acquisition_type": "store_credit", "credit_basis": "60.00",
            },
        )
        self.assertEqual(acquisition.status_code, 201, acquisition.text)
        lot_id = acquisition.json()["id"]
        summary = self.client.get("/api/v1/portfolio/summary", headers=self.headers).json()
        self.assertEqual(Decimal(str(summary["store_credit_balance"])), Decimal("40.00"))

        exit_response = self.client.post(
            f"/api/v1/portfolio/lots/{lot_id}/exit",
            headers=self.headers,
            json={
                "mode": "trade_in", "quantity": 4,
                "market_price_per_card": "10.00", "trade_in_pct": "60",
            },
        )
        self.assertEqual(exit_response.status_code, 200, exit_response.text)
        summary = self.client.get("/api/v1/portfolio/summary", headers=self.headers).json()
        self.assertEqual(Decimal(str(summary["store_credit_balance"])), Decimal("64.00"))
        self.assertEqual(summary["cards_remaining"], 0)

    def test_mixed_acquisition_debits_only_the_credit_portion(self):
        self.client.post(
            "/api/v1/portfolio/store-credit/adjustments",
            headers=self.headers,
            json={"amount": "50.00", "description": "Starting credit"},
        )
        response = self.client.post(
            "/api/v1/portfolio/lots",
            headers=self.headers,
            json={
                "card_name": "Mixed Payment Card", "quantity": 2,
                "acquisition_type": "mixed", "cash_basis": "10.00", "credit_basis": "40.00",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        summary = self.client.get("/api/v1/portfolio/summary", headers=self.headers).json()
        self.assertEqual(Decimal(str(summary["store_credit_balance"])), Decimal("10.00"))
        self.assertEqual(Decimal(str(summary["original_cash_invested"])), Decimal("10.00"))

    def test_online_exit_records_net_cash_and_allocates_basis_once(self):
        acquisition = self.client.post(
            "/api/v1/portfolio/lots",
            headers=self.headers,
            json={
                "card_name": "Cash Card", "quantity": 2,
                "acquisition_type": "cash", "cash_basis": "20.00",
            },
        )
        lot_id = acquisition.json()["id"]
        response = self.client.post(
            f"/api/v1/portfolio/lots/{lot_id}/exit",
            headers=self.headers,
            json={
                "mode": "online_sale", "quantity": 2,
                "market_price_per_card": "15.00", "fee_amount": "2.00",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(Decimal(str(response.json()["realized_cash_pnl"])), Decimal("8.00"))
        summary = self.client.get("/api/v1/portfolio/summary", headers=self.headers).json()
        self.assertEqual(Decimal(str(summary["realized_cash_pnl"])), Decimal("8.00"))

    def test_direct_trade_carries_basis_without_realizing_profit(self):
        acquisition = self.client.post(
            "/api/v1/portfolio/lots",
            headers=self.headers,
            json={
                "card_name": "Outgoing Card", "quantity": 2,
                "acquisition_type": "cash", "cash_basis": "20.00",
            },
        )
        lot_id = acquisition.json()["id"]
        response = self.client.post(
            f"/api/v1/portfolio/lots/{lot_id}/direct-trade",
            headers=self.headers,
            json={
                "outgoing_quantity": 1, "incoming_card_name": "Incoming Card",
                "incoming_quantity": 1, "outgoing_market_value_per_card": "25.00",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(Decimal(str(response.json()["cash_basis_transferred"])), Decimal("10.00"))
        self.assertEqual(Decimal(str(response.json()["realized_pnl"])), Decimal("0.00"))
        positions = self.client.get("/api/v1/portfolio/positions", headers=self.headers).json()
        by_name = {row["card_name"]: row for row in positions}
        self.assertEqual(by_name["Outgoing Card"]["quantity"], 1)
        self.assertEqual(Decimal(str(by_name["Incoming Card"]["cash_basis_remaining"])), Decimal("10.00"))

    def test_position_uses_finish_specific_market_price(self):
        printing_id = "22222222-2222-2222-2222-222222222222"
        with self.Session() as db:
            db.add(TrackedPrinting(scryfall_id=printing_id, name="Foil Test Card"))
            db.commit()
            db.add(PriceObservation(
                scryfall_id=printing_id,
                observed_on=__import__("datetime").date(2026, 12, 23),
                market_usd=Decimal("2.00"),
                foil_usd=Decimal("8.50"),
                etched_usd=Decimal("11.00"),
            ))
            db.commit()
        response = self.client.post(
            "/api/v1/portfolio/lots",
            headers=self.headers,
            json={
                "card_name": "Foil Test Card", "scryfall_id": printing_id,
                "quantity": 2, "finish": "foil",
                "acquisition_type": "cash", "cash_basis": "10.00",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        positions = self.client.get("/api/v1/portfolio/positions", headers=self.headers).json()
        self.assertEqual(Decimal(str(positions[0]["market_price"])), Decimal("8.50"))
        self.assertEqual(Decimal(str(positions[0]["market_value"])), Decimal("17.00"))

    def test_position_uses_exact_printing_market_observation(self):
        with self.Session() as db:
            db.add(TrackedPrinting(scryfall_id="11111111-1111-1111-1111-111111111111", name="Priced Card"))
            db.commit()
            db.add(PriceObservation(
                scryfall_id="11111111-1111-1111-1111-111111111111",
                observed_on=__import__("datetime").date(2026, 12, 23),
                market_usd=Decimal("4.25"),
            ))
            db.commit()
        self.client.post(
            "/api/v1/portfolio/lots",
            headers=self.headers,
            json={
                "card_name": "Priced Card", "scryfall_id": "11111111-1111-1111-1111-111111111111",
                "quantity": 3, "acquisition_type": "cash", "cash_basis": "6.00",
            },
        )
        positions = self.client.get("/api/v1/portfolio/positions", headers=self.headers).json()
        self.assertEqual(Decimal(str(positions[0]["market_value"])), Decimal("12.75"))
        self.assertEqual(Decimal(str(positions[0]["unrealized_market_delta"])), Decimal("6.75"))


if __name__ == "__main__":
    unittest.main()
