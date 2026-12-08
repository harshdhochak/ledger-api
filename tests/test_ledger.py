import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.database import Base, get_db
from app.main import app

TEST_DB_URL = "sqlite:///./test_ledger.db"
engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def setup_and_teardown_db():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    if os.path.exists("test_ledger.db"):
        os.remove("test_ledger.db")


client = TestClient(app)


def register_and_get_headers(email: str, name: str = "Test User") -> dict:
    res = client.post(
        "/auth/register",
        json={"email": email, "full_name": name, "password": "strongpassword123"},
    )
    assert res.status_code == 201
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_full_ledger_idempotency_and_analytics_flow():
    # 1. Register two users and create INR & USD wallets
    alice_headers = register_and_get_headers("alice@example.com", "Alice")
    bob_headers = register_and_get_headers("bob@example.com", "Bob")

    w_alice = client.post(
        "/wallets",
        json={"name": "Alice INR", "currency": "INR", "initial_deposit": "10000.00"},
        headers=alice_headers,
    )
    assert w_alice.status_code == 201
    alice_wallet_id = w_alice.json()["id"]

    w_bob = client.post(
        "/wallets",
        json={"name": "Bob USD", "currency": "USD", "initial_deposit": "0.00"},
        headers=bob_headers,
    )
    assert w_bob.status_code == 201
    bob_wallet_id = w_bob.json()["id"]

    # 2. Execute multi-currency transfer with Idempotency-Key
    transfer_payload = {
        "from_wallet_id": alice_wallet_id,
        "to_wallet_id": bob_wallet_id,
        "amount": "1000.00",
        "category": "CLOUD",
        "description": "AWS server reimbursement",
    }
    idem_headers = {**alice_headers, "Idempotency-Key": "req-unique-001"}

    first_tx = client.post("/wallets/transfer", json=transfer_payload, headers=idem_headers)
    assert first_tx.status_code == 200
    tx_ref_1 = first_tx.json()["transaction_ref"]
    assert first_tx.json()["credited_amount"] == "11.80"  # 1000 INR * 0.0118 = 11.80 USD

    # 3. Replay identical request -> must return cached receipt without double charging
    retry_tx = client.post("/wallets/transfer", json=transfer_payload, headers=idem_headers)
    assert retry_tx.status_code == 200
    assert retry_tx.json()["transaction_ref"] == tx_ref_1

    # Verify Alice's balance was only deducted ONCE (10000 - 1000 = 9000)
    alice_wallets = client.get("/wallets", headers=alice_headers).json()
    assert alice_wallets[0]["balance"] == "9000.00"

    # 4. Overdraft attempt -> must return 400 Bad Request
    overdraft = client.post(
        "/wallets/transfer",
        json={
            "from_wallet_id": alice_wallet_id,
            "to_wallet_id": bob_wallet_id,
            "amount": "99999.00",
            "category": "TRANSFER",
        },
        headers={**alice_headers, "Idempotency-Key": "req-overdraft-002"},
    )
    assert overdraft.status_code == 400

    # 5. SQL Window-Function Analytics & Pandas CSV Export
    summary = client.get("/analytics/burn-summary", headers=alice_headers)
    assert summary.status_code == 200
    categories = summary.json()["categories"]
    assert any(c["category"] == "CLOUD" and c["spend_rank"] == 1 for c in categories)

    csv_res = client.get(f"/analytics/wallets/{alice_wallet_id}/statement.csv", headers=alice_headers)
    assert csv_res.status_code == 200
    assert "running_balance" in csv_res.text
    assert "9000.0" in csv_res.text


def test_unauthorized_access_blocked():
    res = client.get("/wallets")
    assert res.status_code in (401, 403)