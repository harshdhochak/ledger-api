from datetime import datetime
from decimal import Decimal
from typing import List, Literal, Optional
from pydantic import BaseModel, EmailStr, Field, field_validator


# --- Auth Schemas ---
class UserRegister(BaseModel):
    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=6, max_length=72)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


# --- Wallet & Ledger Schemas ---
class WalletCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    currency: Literal["INR", "USD", "EUR", "GBP"] = "INR"
    initial_deposit: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2)


class WalletOut(BaseModel):
    id: int
    name: str
    currency: str
    balance: Decimal
    created_at: datetime

    model_config = {"from_attributes": True}


class TransferRequest(BaseModel):
    from_wallet_id: int
    to_wallet_id: int
    amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)
    category: Literal["TRANSFER", "FOOD", "TRAVEL", "CLOUD", "UTILITIES"] = "TRANSFER"
    description: Optional[str] = Field(default="Wallet transfer", max_length=255)

    @field_validator("to_wallet_id")
    @classmethod
    def prevent_self_transfer(cls, v, info):
        if "from_wallet_id" in info.data and v == info.data["from_wallet_id"]:
            raise ValueError("Source and destination wallets must be different.")
        return v


class SplitParticipant(BaseModel):
    wallet_id: int
    share_amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)


class ExpenseSplitRequest(BaseModel):
    payer_wallet_id: int
    total_amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)
    category: Literal["FOOD", "TRAVEL", "CLOUD", "UTILITIES", "TRANSFER"] = "FOOD"
    description: str = Field(..., min_length=2, max_length=255)
    participants: List[SplitParticipant] = Field(..., min_length=1)


class TransferReceipt(BaseModel):
    transaction_ref: str
    from_wallet_id: int
    to_wallet_id: int
    debited_amount: Decimal
    credited_amount: Decimal
    currency_pair: str
    status: str = "COMPLETED"