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
from app.models import PriceObservation

router = APIRouter(prefix="/api/v1/portfolio", tags=["speculation portfolio"])
CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def realized_cash_return(net_proceeds: Decimal, cash_basis: Decimal, credit_basis: Decimal) -> Decimal:
    return money(net_proceeds - cash_basis - credit_basis)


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
    acquisition_type: str = Field(default="cash", pattern="^(cash|store_credit|trade|mixed)$")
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


class LotExit(BaseModel):
    mode: str = Field(pattern="^(online_sale|trade_in)$")
    quantity: int = Field(gt=0, le=10000)
    market_price_per_card: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    fee_amount: Decimal = Field(default=Decimal("0"), ge=0)
    trade_in_pct: Decimal = Field(default=Decimal("60"), ge=0, le=100)
    notes: str = Field(default="", max_length=2000)


class DirectTradeRequest(BaseModel):
    outgoing_quantity: int = Field(gt=0, le=10000)
    incoming_card_name: str = Field(min_length=1, max_length=300)
    incoming_scryfall_id: str | None = None
    incoming_set_code: str | None = Field(default=None, max_length=20)
    incoming_quantity: int = Field(gt=0, le=10000)
    outgoing_market_value_per_card: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    incoming_finish: str = Field(default="nonfoil", pattern="^(nonfoil|foil|etched)$")
    notes: str = Field(default="", max_length=2000)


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
    cash_basis_remaining: Decimal
    credit_basis_remaining: Decimal
    notes: str
    status: str


@router.get("/summary", dependencies=[Depends(require_portfolio_token)])
def portfolio_summary(db: Session = Depends(get_db)):
    lots = db.scalars(select(PortfolioLot).where(PortfolioLot.quantity_remaining > 0)).all()
    credit = db.scalar(select(func.coalesce(func.sum(StoreCreditEntry.amount), 0))) or Decimal("0")
    cash_basis = sum((lot.cash_basis_remaining for lot in lots), Decimal("0"))
    credit_basis = sum((lot.credit_basis_remaining for lot in lots), Decimal("0"))
    realized = db.scalars(select(PortfolioTransaction)).all()
    realized_cash = sum((realized_cash_return(tx.cash_amount, tx.basis_cash, tx.basis_credit) for tx in realized if tx.transaction_type == "online_sale"), Decimal("0"))
    realized_credit = sum((tx.credit_amount - tx.basis_cash - tx.basis_credit for tx in realized if tx.transaction_type == "trade_in"), Decimal("0"))
    original_cash_invested = sum((tx.cash_amount for tx in realized if tx.transaction_type == "acquisition"), Decimal("0"))
    original_credit_deployed = sum((tx.credit_amount for tx in realized if tx.transaction_type == "acquisition"), Decimal("0"))
    realized_cash_proceeds = sum((tx.cash_amount for tx in realized if tx.transaction_type == "online_sale"), Decimal("0"))
    realized_credit_received = sum((tx.credit_amount for tx in realized if tx.transaction_type == "trade_in"), Decimal("0"))
    return {
        "open_lots": len(lots),
        "cards_remaining": sum(lot.quantity_remaining for lot in lots),
        "cash_basis_remaining": money(cash_basis),
        "credit_basis_remaining": money(credit_basis),
        "original_cash_invested": money(original_cash_invested),
        "original_credit_deployed": money(original_credit_deployed),
        "realized_cash_proceeds": money(realized_cash_proceeds),
        "realized_credit_received": money(realized_credit_received),
        "store_credit_balance": money(credit),
        "realized_cash_pnl": money(realized_cash),
        "realized_credit_pnl": money(realized_credit),
        "accounting_note": "Realized cash and credit results are separate. Current unrealized P&L requires current printing-level prices.",
    }


@router.get("/lots", response_model=list[LotRead], dependencies=[Depends(require_portfolio_token)])
def list_lots(db: Session = Depends(get_db)):
    return db.scalars(select(PortfolioLot).order_by(PortfolioLot.acquired_at.desc(), PortfolioLot.id.desc())).all()


@router.get("/positions", dependencies=[Depends(require_portfolio_token)])
def portfolio_positions(db: Session = Depends(get_db)):
    lots = db.scalars(select(PortfolioLot).where(PortfolioLot.quantity_remaining > 0).order_by(PortfolioLot.card_name.asc())).all()
    positions = []
    for lot in lots:
        latest = None
        price_field = {"nonfoil": "market_usd", "foil": "foil_usd", "etched": "etched_usd"}.get(lot.finish)
        price_column = getattr(PriceObservation, price_field) if price_field else None
        if lot.scryfall_id and price_column is not None:
            latest = db.scalar(select(PriceObservation).where(
                PriceObservation.scryfall_id == lot.scryfall_id,
                price_column.is_not(None),
            ).order_by(PriceObservation.observed_on.desc(), PriceObservation.captured_at.desc()).limit(1))
        price = getattr(latest, price_field) if latest and price_field else None
        market_value = money(price * lot.quantity_remaining) if price is not None else None
        total_basis = lot.cash_basis_remaining + lot.credit_basis_remaining
        positions.append({
            "lot_id": lot.id, "card_name": lot.card_name, "scryfall_id": lot.scryfall_id,
            "set_code": lot.set_code, "finish": lot.finish, "quantity": lot.quantity_remaining,
            "acquired_at": lot.acquired_at, "acquisition_type": lot.acquisition_type,
            "cash_basis": lot.cash_basis, "credit_basis": lot.credit_basis,
            "market_price": price, "market_value": market_value,
            "cash_basis_remaining": lot.cash_basis_remaining,
            "credit_basis_remaining": lot.credit_basis_remaining,
            "unrealized_market_delta": money(market_value - total_basis) if market_value is not None else None,
            "price_as_of": latest.observed_on if latest else None,
            "price_status": "priced" if latest else "unpriced_or_unlinked",
        })
    return positions


@router.post("/lots", response_model=LotRead, status_code=201, dependencies=[Depends(require_portfolio_token)])
def create_lot(payload: LotCreate, db: Session = Depends(get_db)):
    if payload.acquisition_type == "cash" and payload.cash_basis <= 0:
        raise HTTPException(status_code=422, detail="Cash acquisitions require a positive cash basis.")
    if payload.acquisition_type == "store_credit" and payload.credit_basis <= 0:
        raise HTTPException(status_code=422, detail="Store-credit acquisitions require a positive credit basis.")
    if payload.acquisition_type == "trade" and payload.cash_basis + payload.credit_basis <= 0:
        raise HTTPException(status_code=422, detail="Trades require an assigned incoming cost basis.")
    if payload.acquisition_type == "mixed" and (payload.cash_basis <= 0 or payload.credit_basis <= 0):
        raise HTTPException(status_code=422, detail="Mixed acquisitions require positive cash and store-credit basis.")
    lot = PortfolioLot(
        scryfall_id=payload.scryfall_id, card_name=payload.card_name.strip(),
        set_code=payload.set_code, collector_number=payload.collector_number,
        finish=payload.finish, quantity_acquired=payload.quantity,
        quantity_remaining=payload.quantity,
        acquired_at=payload.acquired_at or datetime.now(timezone.utc),
        acquisition_type=payload.acquisition_type, cash_basis=money(payload.cash_basis),
        credit_basis=money(payload.credit_basis), cash_basis_remaining=money(payload.cash_basis),
        credit_basis_remaining=money(payload.credit_basis), notes=payload.notes,
    )
    if payload.acquisition_type in {"store_credit", "mixed"}:
        available_credit = db.scalar(select(func.coalesce(func.sum(StoreCreditEntry.amount), 0))) or Decimal("0")
        if available_credit < payload.credit_basis:
            raise HTTPException(status_code=422, detail="Insufficient store-credit balance for this acquisition.")
    db.add(lot)
    db.flush()
    acquisition = PortfolioTransaction(
        transaction_type="acquisition", card_name=lot.card_name, quantity=payload.quantity,
        lot_id=lot.id, cash_amount=lot.cash_basis, credit_amount=lot.credit_basis,
        market_value=lot.cash_basis + lot.credit_basis, notes=payload.notes,
    )
    db.add(acquisition)
    db.flush()
    if payload.acquisition_type in {"store_credit", "mixed"}:
        db.add(StoreCreditEntry(
            entry_type="debit", amount=-money(payload.credit_basis),
            description=f"Store-credit purchase: {lot.quantity_acquired} x {lot.card_name}",
            transaction_id=acquisition.id,
        ))
    db.commit()
    db.refresh(lot)
    return lot


@router.post("/lots/{lot_id}/exit", dependencies=[Depends(require_portfolio_token)])
def exit_lot(lot_id: int, payload: LotExit, db: Session = Depends(get_db)):
    lot = db.scalar(select(PortfolioLot).where(PortfolioLot.id == lot_id).with_for_update())
    if lot is None:
        raise HTTPException(status_code=404, detail="Acquisition lot not found.")
    if payload.quantity > lot.quantity_remaining:
        raise HTTPException(status_code=422, detail="Exit quantity exceeds the remaining lot quantity.")
    ratio = Decimal(payload.quantity) / Decimal(lot.quantity_remaining)
    cash_basis = money(lot.cash_basis_remaining * ratio)
    credit_basis = money(lot.credit_basis_remaining * ratio)
    market_value = money(payload.market_price_per_card * payload.quantity)
    if payload.mode == "online_sale":
        if payload.fee_amount >= market_value:
            raise HTTPException(status_code=422, detail="Online fees must be lower than gross sale proceeds.")
        proceeds = market_value - payload.fee_amount
        credit_proceeds = Decimal("0")
        transaction_type = "online_sale"
    else:
        proceeds = Decimal("0")
        credit_proceeds = money(market_value * payload.trade_in_pct / 100)
        transaction_type = "trade_in"
    tx = PortfolioTransaction(
        transaction_type=transaction_type, card_name=lot.card_name, quantity=payload.quantity,
        lot_id=lot.id, cash_amount=proceeds, credit_amount=credit_proceeds,
        market_value=market_value, fee_amount=payload.fee_amount,
        basis_cash=cash_basis, basis_credit=credit_basis, notes=payload.notes,
    )
    db.add(tx)
    db.flush()
    if payload.mode == "trade_in":
        db.add(StoreCreditEntry(entry_type="credit", amount=credit_proceeds,
                                description=f"{payload.quantity} x {lot.card_name} trade-in", transaction_id=tx.id))
    lot.quantity_remaining -= payload.quantity
    lot.cash_basis_remaining = money(lot.cash_basis_remaining - cash_basis)
    lot.credit_basis_remaining = money(lot.credit_basis_remaining - credit_basis)
    if lot.quantity_remaining == 0:
        lot.status = "closed"
    db.commit()
    return {
        "transaction_id": tx.id, "card_name": lot.card_name, "quantity_exited": payload.quantity,
        "remaining_quantity": lot.quantity_remaining, "market_value": market_value,
        "cash_proceeds": proceeds, "store_credit_proceeds": credit_proceeds,
        "allocated_cash_basis": cash_basis, "allocated_credit_basis": credit_basis,
        "realized_cash_pnl": realized_cash_return(proceeds, cash_basis, credit_basis) if payload.mode == "online_sale" else None,
        "realized_credit_pnl": money(credit_proceeds - cash_basis - credit_basis) if payload.mode == "trade_in" else None,
    }


@router.post("/lots/{lot_id}/direct-trade", dependencies=[Depends(require_portfolio_token)])
def direct_trade(lot_id: int, payload: DirectTradeRequest, db: Session = Depends(get_db)):
    lot = db.scalar(select(PortfolioLot).where(PortfolioLot.id == lot_id).with_for_update())
    if lot is None:
        raise HTTPException(status_code=404, detail="Acquisition lot not found.")
    if payload.outgoing_quantity > lot.quantity_remaining:
        raise HTTPException(status_code=422, detail="Trade quantity exceeds the remaining lot quantity.")
    ratio = Decimal(payload.outgoing_quantity) / Decimal(lot.quantity_remaining)
    cash_basis = money(lot.cash_basis_remaining * ratio)
    credit_basis = money(lot.credit_basis_remaining * ratio)
    market_value = money(payload.outgoing_market_value_per_card * payload.outgoing_quantity)
    lot.quantity_remaining -= payload.outgoing_quantity
    lot.cash_basis_remaining = money(lot.cash_basis_remaining - cash_basis)
    lot.credit_basis_remaining = money(lot.credit_basis_remaining - credit_basis)
    if lot.quantity_remaining == 0:
        lot.status = "closed"
    incoming = PortfolioLot(
        scryfall_id=payload.incoming_scryfall_id, card_name=payload.incoming_card_name.strip(),
        set_code=payload.incoming_set_code, finish=payload.incoming_finish,
        quantity_acquired=payload.incoming_quantity, quantity_remaining=payload.incoming_quantity,
        acquisition_type="trade", cash_basis=cash_basis, credit_basis=credit_basis,
        cash_basis_remaining=cash_basis, credit_basis_remaining=credit_basis,
        notes=payload.notes or ("Basis carried from trade of " + str(payload.outgoing_quantity) + " x " + lot.card_name + "."),
    )
    db.add(incoming)
    db.flush()
    tx = PortfolioTransaction(
        transaction_type="direct_trade", card_name=lot.card_name, quantity=payload.outgoing_quantity,
        lot_id=lot.id, market_value=market_value, basis_cash=cash_basis,
        basis_credit=credit_basis, notes="Traded for " + str(payload.incoming_quantity) + " x " + incoming.card_name + ". " + payload.notes,
    )
    db.add(tx)
    db.add(PortfolioTransaction(
        transaction_type="trade_acquisition", card_name=incoming.card_name, quantity=payload.incoming_quantity,
        lot_id=incoming.id, market_value=market_value, basis_cash=cash_basis,
        basis_credit=credit_basis, notes="Basis carried forward from lot #" + str(lot.id) + ".",
    ))
    db.commit()
    return {
        "outgoing_lot_id": lot.id, "incoming_lot_id": incoming.id,
        "outgoing_card": lot.card_name, "incoming_card": incoming.card_name,
        "outgoing_quantity": payload.outgoing_quantity, "incoming_quantity": payload.incoming_quantity,
        "market_value_transferred": market_value, "cash_basis_transferred": cash_basis,
        "credit_basis_transferred": credit_basis, "realized_pnl": Decimal("0.00"),
        "note": "No gain is realized at the trade itself; the outgoing cost basis carries into the incoming lot.",
    }


@router.get("/transactions", dependencies=[Depends(require_portfolio_token)])
def list_transactions(limit: int = 100, db: Session = Depends(get_db)):
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 500.")
    rows = db.scalars(select(PortfolioTransaction).order_by(PortfolioTransaction.occurred_at.desc(), PortfolioTransaction.id.desc()).limit(limit)).all()
    return [{
        "id": row.id, "type": row.transaction_type, "occurred_at": row.occurred_at,
        "card_name": row.card_name, "quantity": row.quantity, "lot_id": row.lot_id,
        "cash_amount": row.cash_amount, "credit_amount": row.credit_amount,
        "market_value": row.market_value, "fee_amount": row.fee_amount,
        "basis_cash": row.basis_cash, "basis_credit": row.basis_credit, "notes": row.notes,
    } for row in rows]


@router.get("/store-credit/ledger", dependencies=[Depends(require_portfolio_token)])
def store_credit_ledger(limit: int = 100, db: Session = Depends(get_db)):
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 500.")
    rows = db.scalars(select(StoreCreditEntry).order_by(StoreCreditEntry.occurred_at.desc(), StoreCreditEntry.id.desc()).limit(limit)).all()
    return [{"id": row.id, "occurred_at": row.occurred_at, "type": row.entry_type,
             "amount": row.amount, "description": row.description, "transaction_id": row.transaction_id} for row in rows]


@router.post("/exit-quote", dependencies=[Depends(require_portfolio_token)])
def exit_quote(payload: ExitQuoteRequest):
    gross = payload.market_price * payload.quantity
    online_net = max(Decimal("0"), gross * (Decimal("1") - payload.online_fee_pct / 100) - payload.shipping_cost)
    credit = gross * payload.lgs_trade_pct / 100
    promo_factor = Decimal("1") / (Decimal("1") - payload.promo_discount_pct / 100) if payload.promo_eligible and payload.promo_discount_pct < 100 else Decimal("1")
    buying_power = credit * promo_factor
    return {
        "gross_market_value": money(gross), "online_net_cash": money(online_net),
        "lgs_store_credit": money(credit), "credit_buying_power": money(buying_power),
        "promo_applied": payload.promo_eligible,
        "promo_discount_pct": payload.promo_discount_pct if payload.promo_eligible else Decimal("0"),
        "online_minus_credit_face": money(online_net - credit),
        "online_minus_credit_buying_power": money(online_net - buying_power),
        "assumptions": {"online_fee_pct": payload.online_fee_pct, "shipping_cost": payload.shipping_cost,
                        "lgs_trade_pct": payload.lgs_trade_pct, "promo_requires_confirmed_eligibility": True},
    }


@router.post("/store-credit/adjustments", dependencies=[Depends(require_portfolio_token)])
def add_credit_adjustment(payload: CreditAdjustment, db: Session = Depends(get_db)):
    entry = StoreCreditEntry(entry_type="credit", amount=money(payload.amount), description=payload.description)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    balance = db.scalar(select(func.coalesce(func.sum(StoreCreditEntry.amount), 0))) or Decimal("0")
    return {"id": entry.id, "balance": money(balance)}
