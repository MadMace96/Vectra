from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import os
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.portfolio_models import PortfolioLot, PortfolioTransaction, StoreCreditEntry

router = APIRouter(prefix="/api/v1/portfolio", tags=["speculation portfolio"])
CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def require_portfolio_token(x_vectra_token: str | None = Header(default=None, alias="X-Vectra-Token")) -> None:
    expected = os.getenv("VECTRA_API_TOKEN")
    if not expected:
        raise HTTPException(status_code=503, detail="Portfolio access is not configured.")
    if not x_vectra_token or not secrets.compare_digest(x_vectra_token, expected):
        raise HTTPException(status_code=401, detail="Invalid API token.")


class LotCreate(BaseModel):
    scryfall_id: str | None = None
    card_name: str = Field(min_length=1, max_length=300)
    set_code: str | None = Field(default=None, max_length=20)
    collector_number: str | None = Field(default=None, max_length=40)
    finish: str = Field(default="nonfoil", pattern="^(nonfoil|foil|etched)$")
    quantity: int = Field(gt=0, le=10000)
    acquired_at: datetime | None = None
    acquisition_type: str = Field(default="cash", pattern="^(cash|store_credit|trade)$")
    cash_basis: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    credit_basis: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    notes: str = Field(default="", max_length=4000)


class ExitQuoteRequest(BaseModel):
    market_price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    quantity: int = Field(gt=0, le=10000)
    online_fee_pct: Decimal = Field(default=Decimal("15"), ge=0, le=100)
    shipping_cost: Decimal = Field(default=Decimal("0"), ge=0)
    lgs_trade_pct: Decimal = Field(default=Decimal("60"), ge=0, le=100)
    promo_discount_pct: Decimal = Field(default=Decimal("15"), ge=0, le=100)
    promo_eligible: bool = False


class CreditAdjustment(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    description: str = Field(min_length=1, max_length=500)


class LotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    card_name: str
    scryfall_id: str | None
    set_code: str | None
    collector_number: str | None
    finish: str
    quantity_acquired: int
    quantity_remaining: int
    acquired_at: datetime
    acquisition_type: str
    cash_basis: Decimal
    credit_basis: Decimal
    notes: str
    status: str


@router.get("/summary", dependencies=[Depends(require_portfolio_token)])
def portfolio_summary(db: Session = Depends(get_db)):
    lots = db.scalars(select(PortfolioLot).where(PortfolioLot.quantity_remaining > 0)).all()
    credit = db.scalar(select(func.coalesce(func.sum(StoreCreditEntry.amount), 0))) or Decimal("0")
    cash_basis = sum((lot.cash_basis for lot in lots), Decimal("0"))
    credit_basis = sum((lot.credit_basis for lot in lots), Decimal("0"))
    return {
        "open_lots": len(lots),
        "cards_remaining": sum(lot.quantity_remaining for lot in lots),
        "cash_basis_remaining": money(cash_basis),
        "credit_basis_remaining": money(credit_basis),
        "store_credit_balance": money(credit),
        "accounting_note": "Market value and unrealized P&L require current printing-level prices; basis and credit are ledger-derived.",
    }


@router.get("/lots", response_model=list[LotRead], dependencies=[Depends(require_portfolio_token)])
def list_lots(db: Session = Depends(get_db)):
    return db.scalars(select(PortfolioLot).order_by(PortfolioLot.acquired_at.desc(), PortfolioLot.id.desc())).all()


@router.post("/lots", response_model=LotRead, status_code=201, dependencies=[Depends(require_portfolio_token)])
def create_lot(payload: LotCreate, db: Session = Depends(get_db)):
    if payload.acquisition_type == "cash" and payload.cash_basis <= 0:
        raise HTTPException(status_code=422, detail="Cash acquisitions require a positive cash basis.")
    if payload.acquisition_type == "store_credit" and payload.credit_basis <= 0:
        raise HTTPException(status_code=422, detail="Store-credit acquisitions require a positive credit basis.")
    if payload.acquisition_type == "trade" and payload.cash_basis + payload.credit_basis <= 0:
        raise HTTPException(status_code=422, detail="Trades require an assigned incoming cost basis.")
    lot = PortfolioLot(
        scryfall_id=payload.scryfall_id, card_name=payload.card_name.strip(),
        set_code=payload.set_code, collector_number=payload.collector_number,
        finish=payload.finish, quantity_acquired=payload.quantity,
        quantity_remaining=payload.quantity,
        acquired_at=payload.acquired_at or datetime.now(timezone.utc),
        acquisition_type=payload.acquisition_type, cash_basis=money(payload.cash_basis),
        credit_basis=money(payload.credit_basis), notes=payload.notes,
    )
    db.add(lot)
    db.flush()
    db.add(PortfolioTransaction(
        transaction_type="acquisition", card_name=lot.card_name, quantity=payload.quantity,
        lot_id=lot.id, cash_amount=lot.cash_basis, credit_amount=lot.credit_basis,
        market_value=lot.cash_basis + lot.credit_basis, notes=payload.notes,
    ))
    db.commit()
    db.refresh(lot)
    return lot


@router.post("/exit-quote", dependencies=[Depends(require_portfolio_token)])
def exit_quote(payload: ExitQuoteRequest):
    gross = payload.market_price * payload.quantity
    online_net = max(Decimal("0"), gross * (Decimal("1") - payload.online_fee_pct / 100) - payload.shipping_cost)
    credit = gross * payload.lgs_trade_pct / 100
    promo_factor = Decimal("1") / (Decimal("1") - payload.promo_discount_pct / 100) if payload.promo_eligible and payload.promo_discount_pct < 100 else Decimal("1")
    buying_power = credit * promo_factor
    return {
        "gross_market_value": money(gross),
        "online_net_cash": money(online_net),
        "lgs_store_credit": money(credit),
        "credit_buying_power": money(buying_power),
        "promo_applied": payload.promo_eligible,
        "promo_discount_pct": payload.promo_discount_pct if payload.promo_eligible else Decimal("0"),
        "online_minus_credit_face": money(online_net - credit),
        "online_minus_credit_buying_power": money(online_net - buying_power),
        "assumptions": {
            "online_fee_pct": payload.online_fee_pct,
            "shipping_cost": payload.shipping_cost,
            "lgs_trade_pct": payload.lgs_trade_pct,
            "promo_requires_confirmed_eligibility": True,
        },
    }


@router.post("/store-credit/adjustments", dependencies=[Depends(require_portfolio_token)])
def add_credit_adjustment(payload: CreditAdjustment, db: Session = Depends(get_db)):
    # Positive adjustments represent credit added. Spending is recorded as a negative
    # ledger entry by the corresponding future redemption workflow.
    entry = StoreCreditEntry(entry_type="credit", amount=money(payload.amount), description=payload.description)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return {"id": entry.id, "balance": money(db.scalar(select(func.coalesce(func.sum(StoreCreditEntry.amount), 0))) or Decimal("0"))}
