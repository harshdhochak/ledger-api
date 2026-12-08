# Multi-Currency Team Wallet & Idempotent Ledger API

A production-grade fintech backend built with **Python 3, FastAPI, Pydantic, SQLAlchemy, JWT, Pandas, and PyTest**.

## Key Engineering Features
- **Double-Entry Bookkeeping & ACID Transactions:** Every wallet transfer records paired `DEBIT` and `CREDIT` rows linked by a `transaction_ref`, rolling back atomically on failure.
- **Idempotency-Key Deduplication:** Caches responses per `Idempotency-Key` header to prevent duplicate balance deductions during network retries.
- **Multi-Currency FX Engine:** Executes exact `Decimal` (`ROUND_HALF_UP`) currency conversions across `INR`, `USD`, `EUR`, and `GBP`, plus atomic multi-wallet expense splitting.
- **SQL Analytics & Pandas Exports:** Computes category spend rankings via `GROUP BY`, `CASE WHEN`, and `DENSE_RANK()` window functions, and streams running-balance `.csv` statements via Pandas.
- **JWT Authentication & Automated Testing:** Stateless `Bearer` token security verified by an isolated `PyTest` integration suite.

## Local Setup
```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload