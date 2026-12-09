# LedgerFlow — Multi-Currency Team Wallet & Idempotent Ledger API

* **Live Dashboard:** https://ledger-api-mba8.onrender.com
* **Interactive API Docs (Swagger):** https://ledger-api-mba8.onrender.com/docs

An ACID-compliant, double-entry financial ledger and team expense-splitting service built with **FastAPI**, **SQLAlchemy**, **Pandas**, and **Tailwind CSS**.

## Core Engineering Highlights
* **Idempotency-Key Deduplication:** Enforces database-level uniqueness on `Idempotency-Key` headers (`POST /wallets/transfer`) to prevent duplicate debits on client retries.
* **ACID Double-Entry Bookkeeping:** Every transfer and expense split writes paired immutable `DEBIT` and `CREDIT` entries linked by a `transaction_ref`, rolling back atomically on validation errors or overdrafts.
* **Exact `Decimal` Arithmetic & Live FX Engine:** Uses `decimal.Decimal` (`ROUND_HALF_UP`) to reduce floating-point drift, backed by live ECB exchange rates with a 10-minute TTL cache and deterministic offline fallback.
* **Multi-Currency Expense Splitting (`POST /wallets/split-expense`):** Settles shared bills denominated in the payer's currency across multi-currency participant wallets in a single transaction.
* **SQL Window Analytics & Pandas Reconciliation:** Ranks category spend via parameterized SQL `DENSE_RANK()` queries and generates audit-ready CSV wallet statements with chronological running balances via Pandas.

## Local Setup
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload