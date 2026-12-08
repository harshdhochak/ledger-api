import io
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.auth import get_current_user
from app.database import get_db
from app.models import LedgerEntry, User, Wallet

router = APIRouter(prefix="/analytics", tags=["SQL Analytics & Exports"])


@router.get("/burn-summary")
def get_spend_analytics(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Executes a parameterized SQL query using GROUP BY, CASE WHEN, and DENSE_RANK()
    window functions across all wallets owned by the authenticated user.
    """
    query = text("""
        SELECT
            le.category AS category,
            COUNT(*) AS tx_count,
            ROUND(SUM(CASE WHEN le.entry_type = 'DEBIT' THEN le.amount ELSE 0 END), 2) AS total_spent,
            ROUND(SUM(CASE WHEN le.entry_type = 'CREDIT' THEN le.amount ELSE 0 END), 2) AS total_received,
            DENSE_RANK() OVER (
                ORDER BY SUM(CASE WHEN le.entry_type = 'DEBIT' THEN le.amount ELSE 0 END) DESC
            ) AS spend_rank
        FROM ledger_entries le
        JOIN wallets w ON le.wallet_id = w.id
        WHERE w.owner_id = :owner_id
        GROUP BY le.category
        ORDER BY spend_rank ASC;
    """)

    rows = db.execute(query, {"owner_id": current_user.id}).mappings().all()
    return {
        "user_id": current_user.id,
        "categories": [dict(r) for r in rows],
    }


@router.get("/wallets/{wallet_id}/statement.csv")
def export_wallet_statement_csv(
    wallet_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    wallet = db.query(Wallet).filter(Wallet.id == wallet_id).first()
    if not wallet:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wallet not found.")
    if wallet.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    entries = (
        db.query(LedgerEntry)
        .filter(LedgerEntry.wallet_id == wallet_id)
        .order_by(LedgerEntry.created_at.asc())
        .all()
    )

    records = [
        {
            "transaction_ref": e.transaction_ref,
            "timestamp_utc": e.created_at.isoformat() if e.created_at else "",
            "entry_type": e.entry_type,
            "category": e.category,
            "amount": float(e.amount),
            "signed_delta": float(e.amount) if e.entry_type == "CREDIT" else -float(e.amount),
            "description": e.description or "",
        }
        for e in entries
    ]

    df = pd.DataFrame(records)
    if not df.empty:
        df["running_balance"] = df["signed_delta"].cumsum().round(2)
    else:
        df = pd.DataFrame(
            columns=[
                "transaction_ref",
                "timestamp_utc",
                "entry_type",
                "category",
                "amount",
                "signed_delta",
                "description",
                "running_balance",
            ]
        )

    csv_buffer = io.StringIO()
    df.to_csv(csv_buffer, index=False)
    csv_buffer.seek(0)

    filename = f"wallet_{wallet_id}_{wallet.currency}_statement.csv"
    return StreamingResponse(
        iter([csv_buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )