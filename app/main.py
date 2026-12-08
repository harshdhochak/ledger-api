from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.database import Base, engine
from app.routers import analytics, auth, wallets

# Create all SQL tables on startup if they do not exist yet
Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="Multi-Currency Team Wallet & Idempotent Ledger API",
    description=(
        "ACID-compliant double-entry ledger API with JWT auth, "
        "idempotency-key deduplication, multi-currency FX conversion, "
        "SQL window-function analytics, and Pandas CSV exports."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(wallets.router)
app.include_router(analytics.router)


@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "healthy", "service": "ledger-api"}