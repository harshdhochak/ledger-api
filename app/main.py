from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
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

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"

app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

app.include_router(auth.router)
app.include_router(wallets.router)
app.include_router(analytics.router)


@app.get("/", include_in_schema=False)
def serve_dashboard():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "healthy", "service": "ledger-api"}