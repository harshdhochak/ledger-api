from datetime import datetime
from decimal import Decimal
from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

SupportedCurrency = Literal["USD", "INR", "EUR", "GBP"]


# --- Auth Schemas ---
class UserRegister(BaseModel):
    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


# --- Wallet Schemas ---
class WalletCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    currency: SupportedCurrency
    initial_deposit: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))


class WalletOut(BaseModel):
    id: int
    owner_id: int
    name: str
    currency: str
    balance: Decimal
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# --- Transfer & Ledger Schemas ---
class TransferRequest(BaseModel):
    from_wallet_id: int
    to_wallet_id: int
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    category: str = Field(default="TRANSFER", max_length=50)
    description: str = Field(default="Wallet transfer", max_length=255)

    @field_validator("to_wallet_id")
    @classmethod
    def wallets_must_differ(cls, v: int, info) -> int:
        if "from_wallet_id" in info.data and v == info.data["from_wallet_id"]:
            raise ValueError("Source and destination wallets must be different.")
        return v


class TransferReceipt(BaseModel):
    transaction_ref: str
    from_wallet_id: int
    to_wallet_id: int
    debited_amount: Decimal
    credited_amount: Decimal
    currency_pair: str
    status: str = "COMMITTED"


# --- Team Expense Split Schemas ---
class SplitParticipant(BaseModel):
    wallet_id: int
    share_amount: Decimal = Field(..., gt=Decimal("0.00"))


class ExpenseSplitRequest(BaseModel):
    payer_wallet_id: int
    total_amount: Decimal = Field(..., gt=Decimal("0.00"))
    category: str = Field(default="FOOD", max_length=50)
    description: str = Field(default="Team expense split", max_length=255)
    participants: List[SplitParticipant] = Field(..., min_length=2)


# --- Analytics Schemas ---
class CategorySpendRow(BaseModel):
    spend_rank: int
    category: str
    total_spent: Decimal
    total_received: Decimal
    tx_count: int


class AnalyticsSummaryOut(BaseModel):
    user_id: int
    categories: List[CategorySpendRow]
    note: Optional[str] = None