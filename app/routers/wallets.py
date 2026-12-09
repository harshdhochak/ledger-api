import json
import time
import urllib.request
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.auth import get_current_user
from app.database import get_db
from app.models import IdempotencyRecord, LedgerEntry, User, Wallet
from app.schemas import (
    ExpenseSplitRequest,
    TransferReceipt,
    TransferRequest,
    WalletCreate,
    WalletOut,
)

router = APIRouter(prefix="/wallets", tags=["Wallets & Ledger"])

# Fallback FX rates relative to 1 USD (used if offline or during isolated tests)
FALLBACK_RATES_TO_USD: Dict[str, Decimal] = {
    "USD": Decimal("1.000000"),
    "INR": Decimal("0.010830"),
    "EUR": Decimal("1.080000"),
    "GBP": Decimal("1.270000"),
}

_fx_cache = {"rates": FALLBACK_RATES_TO_USD.copy(), "expires_at": 0.0}


def get_fx_rates_to_usd() -> Dict[str, Decimal]:
    now = time.time()
    if now < _fx_cache["expires_at"]:
        return _fx_cache["rates"]

    try:
        req = urllib.request.urlopen(
            "https://api.frankfurter.app/latest?from=USD&to=INR,EUR,GBP", timeout=2.0
        )
        data = json.loads(req.read().decode("utf-8"))
        rates: Dict[str, Decimal] = {"USD": Decimal("1.000000")}
        for curr, per_usd in data.get("rates", {}).items():
            rates[curr] = (Decimal("1") / Decimal(str(per_usd))).quantize(
                Decimal("0.000001"), rounding=ROUND_HALF_UP
            )
        _fx_cache["rates"] = rates
        _fx_cache["expires_at"] = now + 600  # Cache live rates for 10 minutes
        return rates
    except Exception:
        return _fx_cache["rates"]


def convert_currency(amount: Decimal, from_curr: str, to_curr: str) -> Decimal:
    if from_curr == to_curr:
        return amount
    rates = get_fx_rates_to_usd()
    usd_value = amount * rates[from_curr]
    converted = usd_value / rates[to_curr]
    return converted.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@router.post("", response_model=WalletOut, status_code=status.HTTP_201_CREATED)
def create_wallet(
    payload: WalletCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    wallet = Wallet(
        owner_id=current_user.id,
        name=payload.name,
        currency=payload.currency,
        balance=payload.initial_deposit,
    )
    db.add(wallet)
    db.flush()

    if payload.initial_deposit > 0:
        db.add(
            LedgerEntry(
                transaction_ref=f"DEP-{uuid.uuid4().hex[:12].upper()}",
                wallet_id=wallet.id,
                entry_type="CREDIT",
                category="DEPOSIT",
                amount=payload.initial_deposit,
                description="Initial wallet deposit",
            )
        )

    db.commit()
    db.refresh(wallet)
    return wallet


@router.get("", response_model=List[WalletOut])
def list_my_wallets(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return db.query(Wallet).filter(Wallet.owner_id == current_user.id).all()


@router.post("/transfer", response_model=TransferReceipt)
def transfer_funds(
    payload: TransferRequest,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if idempotency_key:
        cached = (
            db.query(IdempotencyRecord)
            .filter(IdempotencyRecord.idempotency_key == idempotency_key)
            .first()
        )
        if cached:
            if cached.user_id != current_user.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Idempotency key belongs to another user.",
                )
            return TransferReceipt(**json.loads(cached.response_body))

    try:
        source = db.query(Wallet).filter(Wallet.id == payload.from_wallet_id).first()
        dest = db.query(Wallet).filter(Wallet.id == payload.to_wallet_id).first()

        if not source or not dest:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wallet not found.")

        if source.owner_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not own the source wallet.",
            )

        if Decimal(str(source.balance)) < payload.amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Insufficient wallet balance.",
            )

        credited_amount = convert_currency(payload.amount, source.currency, dest.currency)
        tx_ref = f"TXN-{uuid.uuid4().hex[:12].upper()}"

        source.balance = Decimal(str(source.balance)) - payload.amount
        dest.balance = Decimal(str(dest.balance)) + credited_amount

        db.add(
            LedgerEntry(
                transaction_ref=tx_ref,
                wallet_id=source.id,
                entry_type="DEBIT",
                category=payload.category,
                amount=payload.amount,
                description=payload.description,
            )
        )
        db.add(
            LedgerEntry(
                transaction_ref=tx_ref,
                wallet_id=dest.id,
                entry_type="CREDIT",
                category=payload.category,
                amount=credited_amount,
                description=payload.description,
            )
        )

        receipt = TransferReceipt(
            transaction_ref=tx_ref,
            from_wallet_id=source.id,
            to_wallet_id=dest.id,
            debited_amount=payload.amount,
            credited_amount=credited_amount,
            currency_pair=f"{source.currency}->{dest.currency}",
        )

        if idempotency_key:
            db.add(
                IdempotencyRecord(
                    idempotency_key=idempotency_key,
                    user_id=current_user.id,
                    response_status=200,
                    response_body=receipt.model_dump_json(),
                )
            )

        db.commit()
        return receipt

    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Concurrent duplicate request detected; retry safely.",
        )
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Transaction rolled back due to an internal error.",
        )


@router.post("/split-expense")
def split_team_expense(
    payload: ExpenseSplitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    shares_sum = sum(p.share_amount for p in payload.participants)
    if shares_sum != payload.total_amount:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Participant shares ({shares_sum}) must equal total_amount ({payload.total_amount}).",
        )

    payer = db.query(Wallet).filter(Wallet.id == payload.payer_wallet_id).first()
    if not payer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payer wallet not found.")
    if payer.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not your wallet.")

    tx_ref = f"SPL-{uuid.uuid4().hex[:12].upper()}"
    settled = []

    try:
        for part in payload.participants:
            if part.wallet_id == payer.id:
                continue
            member_wallet = db.query(Wallet).filter(Wallet.id == part.wallet_id).first()
            if not member_wallet:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Participant wallet {part.wallet_id} not found.",
                )

            # Convert share FROM payer's bill currency INTO participant's wallet currency
            debit_in_member_curr = convert_currency(
                part.share_amount, payer.currency, member_wallet.currency
            )

            if Decimal(str(member_wallet.balance)) < debit_in_member_curr:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Wallet {part.wallet_id} has insufficient balance ({debit_in_member_curr} {member_wallet.currency} required).",
                )

            member_wallet.balance = Decimal(str(member_wallet.balance)) - debit_in_member_curr
            payer.balance = Decimal(str(payer.balance)) + part.share_amount

            db.add(
                LedgerEntry(
                    transaction_ref=tx_ref,
                    wallet_id=member_wallet.id,
                    entry_type="DEBIT",
                    category=payload.category,
                    amount=debit_in_member_curr,
                    description=f"Split ({part.share_amount} {payer.currency}): {payload.description}",
                )
            )
            db.add(
                LedgerEntry(
                    transaction_ref=tx_ref,
                    wallet_id=payer.id,
                    entry_type="CREDIT",
                    category=payload.category,
                    amount=part.share_amount,
                    description=f"Split reimbursement: {payload.description}",
                )
            )
            settled.append({
                "from_wallet_id": member_wallet.id,
                "debited": f"{debit_in_member_curr} {member_wallet.currency}",
                "credited_to_payer": f"{part.share_amount} {payer.currency}",
            })

        db.commit()
        return {"transaction_ref": tx_ref, "status": "SETTLED", "settlements": settled}

    except HTTPException:
        db.rollback()
        raise


@router.get("/transactions")
def list_recent_transactions(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user_wallets = db.query(Wallet).filter(Wallet.owner_id == current_user.id).all()
    if not user_wallets:
        return []

    wallet_currency_map = {w.id: w.currency for w in user_wallets}

    entries = (
        db.query(LedgerEntry)
        .filter(LedgerEntry.wallet_id.in_(wallet_currency_map.keys()))
        .order_by(LedgerEntry.id.desc())
        .limit(20)
        .all()
    )
    return [
        {
            "id": e.id,
            "transaction_ref": e.transaction_ref,
            "wallet_id": e.wallet_id,
            "entry_type": e.entry_type,
            "amount": float(e.amount),
            "currency": wallet_currency_map.get(e.wallet_id, ""),
            "category": e.category,
            "description": e.description,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in entries
    ]