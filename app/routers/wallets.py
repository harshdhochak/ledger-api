import json
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional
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

# Reference FX rates relative to 1 USD (production-ready Decimal math)
FX_RATES_TO_USD = {
    "USD": Decimal("1.0000"),
    "INR": Decimal("0.0118"),
    "EUR": Decimal("1.0800"),
    "GBP": Decimal("1.2700"),
}


def convert_currency(amount: Decimal, from_curr: str, to_curr: str) -> Decimal:
    if from_curr == to_curr:
        return amount
    usd_value = amount * FX_RATES_TO_USD[from_curr]
    converted = usd_value / FX_RATES_TO_USD[to_curr]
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
    db.flush()  # Populates wallet.id before commit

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
    # 1. Return cached receipt immediately if this Idempotency-Key was already processed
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
        # 2. Fetch and validate source & destination wallets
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

        # 3. Compute FX conversion and execute double-entry update atomically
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
            if Decimal(str(member_wallet.balance)) < part.share_amount:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Wallet {part.wallet_id} has insufficient balance for split.",
                )

            credited = convert_currency(part.share_amount, member_wallet.currency, payer.currency)
            member_wallet.balance = Decimal(str(member_wallet.balance)) - part.share_amount
            payer.balance = Decimal(str(payer.balance)) + credited

            db.add(
                LedgerEntry(
                    transaction_ref=tx_ref,
                    wallet_id=member_wallet.id,
                    entry_type="DEBIT",
                    category=payload.category,
                    amount=part.share_amount,
                    description=f"Split: {payload.description}",
                )
            )
            db.add(
                LedgerEntry(
                    transaction_ref=tx_ref,
                    wallet_id=payer.id,
                    entry_type="CREDIT",
                    category=payload.category,
                    amount=credited,
                    description=f"Split reimbursement: {payload.description}",
                )
            )
            settled.append({"from_wallet_id": member_wallet.id, "debited": str(part.share_amount)})

        db.commit()
        return {"transaction_ref": tx_ref, "status": "SETTLED", "settlements": settled}

    except HTTPException:
        db.rollback()
        raise