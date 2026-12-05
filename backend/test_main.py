import os
import sqlite3
import pytest
from unittest.mock import MagicMock, patch

# Set temporary test database environment variable before importing main
TEST_DB = "test_finance.db"
os.environ["DATABASE_PATH"] = TEST_DB

from fastapi.testclient import TestClient
from main import app, init_db, DB_PATH

client = TestClient(app)

@pytest.fixture(autouse=True)
def setup_and_teardown_db():
    # Setup test DB
    init_db()
    yield
    # Clean up test DB file
    if os.path.exists(TEST_DB):
        try:
            os.remove(TEST_DB)
        except PermissionError:
            pass

def test_crud_transactions():
    # 1. Get initial transactions (should be empty)
    response = client.get("/api/transactions")
    assert response.status_code == 200
    assert response.json() == []

    # 2. Add a new transaction
    payload = {
        "description": "Weekly Groceries",
        "amount": 75.50,
        "category": "Food",
        "type": "expense",
        "date": "2026-07-26",
        "payment_method": "UPI"
    }
    response = client.post("/api/transactions", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["description"] == payload["description"]
    assert data["amount"] == payload["amount"]
    assert data["category"] == payload["category"]
    assert data["type"] == payload["type"]
    assert data["date"] == payload["date"]
    assert data["payment_method"] == payload["payment_method"]
    assert "id" in data
    tx_id = data["id"]

    # 3. Get transactions again (should contain 1 transaction)
    response = client.get("/api/transactions")
    assert response.status_code == 200
    txs = response.json()
    assert len(txs) == 1
    assert txs[0]["id"] == tx_id
    assert txs[0]["payment_method"] == "UPI"

    # 4. Try adding transaction with invalid data
    bad_payload = payload.copy()
    bad_payload["type"] = "invalid_type"
    response = client.post("/api/transactions", json=bad_payload)
    assert response.status_code == 400

    bad_payload2 = payload.copy()
    bad_payload2["amount"] = -10.0
    response = client.post("/api/transactions", json=bad_payload2)
    assert response.status_code == 400

    bad_payload3 = payload.copy()
    bad_payload3["description"] = "   "
    response = client.post("/api/transactions", json=bad_payload3)
    assert response.status_code == 400

    bad_payload4 = payload.copy()
    bad_payload4["date"] = "invalid-date"
    response = client.post("/api/transactions", json=bad_payload4)
    assert response.status_code == 400

    # 5. Update transaction (PUT)
    update_payload = {
        "description": "Weekly Groceries & Snacks",
        "amount": 85.00,
        "category": "Food",
        "type": "expense",
        "date": "2026-07-27",
        "payment_method": "Credit Card"
    }
    put_response = client.put(f"/api/transactions/{tx_id}", json=update_payload)
    assert put_response.status_code == 200
    updated_data = put_response.json()
    assert updated_data["description"] == "Weekly Groceries & Snacks"
    assert updated_data["amount"] == 85.00
    assert updated_data["date"] == "2026-07-27"
    assert updated_data["payment_method"] == "Credit Card"
    assert updated_data["id"] == tx_id

    legacy_update_payload = update_payload.copy()
    legacy_update_payload.pop("payment_method")
    legacy_update = client.put(f"/api/transactions/{tx_id}", json=legacy_update_payload)
    assert legacy_update.status_code == 200
    assert legacy_update.json()["payment_method"] == "Credit Card"

    # 6. Try updating non-existent transaction
    bad_put = client.put("/api/transactions/9999", json=update_payload)
    assert bad_put.status_code == 404

    # 7. Delete transaction
    response = client.delete(f"/api/transactions/{tx_id}")
    assert response.status_code == 204

    # 8. Verify empty list again
    response = client.get("/api/transactions")
    assert response.status_code == 200
    assert response.json() == []

def test_transaction_without_payment_method_remains_compatible():
    response = client.post("/api/transactions", json={
        "description": "Older client transaction",
        "amount": 12.0,
        "category": "Other",
        "type": "expense",
        "date": "2026-07-26"
    })
    assert response.status_code == 201
    assert response.json()["payment_method"] is None

    bad_payload = response.json()
    bad_payload["payment_method"] = "Bank Transfer"
    invalid_response = client.post("/api/transactions", json=bad_payload)
    assert invalid_response.status_code == 400

def test_init_db_migrates_existing_sqlite_transactions(tmp_path, monkeypatch):
    legacy_db = tmp_path / "legacy_finance.db"
    conn = sqlite3.connect(legacy_db)
    conn.execute("""
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            description TEXT NOT NULL,
            amount REAL NOT NULL,
            category TEXT NOT NULL,
            type TEXT NOT NULL,
            date TEXT NOT NULL
        )
    """)
    conn.execute(
        "INSERT INTO transactions (description, amount, category, type, date) VALUES (?, ?, ?, ?, ?)",
        ("Legacy expense", 10.0, "Other", "expense", "2026-07-26")
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr("main.DB_PATH", str(legacy_db))
    init_db()

    conn = sqlite3.connect(legacy_db)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(transactions)").fetchall()}
    payment_method = conn.execute("SELECT payment_method FROM transactions").fetchone()[0]
    conn.close()
    assert "payment_method" in columns
    assert payment_method is None

    # 9. Try deleting non-existent transaction
    response = client.delete("/api/transactions/9999")
    assert response.status_code == 404

def test_insights_no_api_key():
    # Test insights with fallback when GEMINI_API_KEY is not set
    with patch.dict(os.environ, {}, clear=True):
        # We also need to keep DATABASE_PATH in os.environ for the test database to stay test_finance.db
        with patch.dict(os.environ, {"DATABASE_PATH": TEST_DB}):
            # Insert a quick transaction
            client.post("/api/transactions", json={
                "description": "Salary",
                "amount": 2000.00,
                "category": "Salary",
                "type": "income",
                "date": "2026-07-01"
            })
            
            response = client.post("/api/insights")
            assert response.status_code == 200
            res_data = response.json()
            assert "Demo Mode" in res_data["insight"]
            assert "Total Income is ₹2000.00" in res_data["insight"]

            response_q = client.post("/api/insights", json={"question": "Can I buy a laptop?"})
            assert response_q.status_code == 200
            res_data_q = response_q.json()
            assert "Demo Mode" in res_data_q["insight"]
            assert "Can I buy a laptop?" in res_data_q["insight"]

@patch("google.genai.Client")
def test_insights_with_api_key(mock_client_class):
    # Setup mock response
    mock_client_instance = MagicMock()
    mock_response = MagicMock()
    mock_response.text = "AI Financial Advice: Great job saving money!"
    mock_client_instance.models.generate_content.return_value = mock_response
    mock_client_class.return_value = mock_client_instance

    # Mock environment variable for GEMINI_API_KEY
    with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-api-key", "DATABASE_PATH": TEST_DB}):
        client.post("/api/transactions", json={
            "description": "Salary",
            "amount": 2000.00,
            "category": "Salary",
            "type": "income",
            "date": "2026-07-01"
        })
        
        response = client.post("/api/insights", json={"question": "Analyze my income"})
        assert response.status_code == 200
        assert response.json()["insight"] == "AI Financial Advice: Great job saving money!"
        
        assert mock_client_class.call_count == 1
        assert mock_client_class.call_args[1]["api_key"] == "fake-api-key"
        mock_client_instance.models.generate_content.assert_called_once()

def test_monthly_analytics():
    with patch.dict(os.environ, {"DATABASE_PATH": TEST_DB}):
        # 1. Test empty database analytics
        res_empty = client.get("/api/analytics/monthly")
        assert res_empty.status_code == 200
        data_empty = res_empty.json()
        assert "selected_month" in data_empty
        assert "months" in data_empty
        assert "selected_month_detail" in data_empty
        assert data_empty["selected_month_detail"]["total_expense"] == 0.0

        # 2. Add transactions across multiple months
        # July 2026: Income ₹10,000, Food ₹1,500, Utilities ₹500
        client.post("/api/transactions", json={
            "description": "Salary July",
            "amount": 10000.0,
            "category": "Salary",
            "type": "income",
            "date": "2026-07-01"
        })
        client.post("/api/transactions", json={
            "description": "Groceries",
            "amount": 1500.0,
            "category": "Food",
            "type": "expense",
            "date": "2026-07-10"
        })
        client.post("/api/transactions", json={
            "description": "Electricity",
            "amount": 500.0,
            "category": "Utilities",
            "type": "expense",
            "date": "2026-07-15"
        })

        # August 2026: Income ₹12,000, Food ₹2,000, Leisure ₹1,000
        client.post("/api/transactions", json={
            "description": "Salary August",
            "amount": 12000.0,
            "category": "Salary",
            "type": "income",
            "date": "2026-08-01"
        })
        client.post("/api/transactions", json={
            "description": "Dinner Out",
            "amount": 2000.0,
            "category": "Food",
            "type": "expense",
            "date": "2026-08-05"
        })
        client.post("/api/transactions", json={
            "description": "Shopping",
            "amount": 1000.0,
            "category": "Leisure",
            "type": "expense",
            "date": "2026-08-20"
        })

        # 3. Query all months analytics
        res = client.get("/api/analytics/monthly")
        assert res.status_code == 200
        data = res.json()
        assert len(data["months"]) >= 2

        # Check July summary
        july = next((m for m in data["months"] if m["year_month"] == "2026-07"), None)
        assert july is not None
        assert july["total_expense"] == 2000.0
        assert july["total_income"] == 10000.0
        assert july["net_savings"] == 8000.0
        assert july["savings_rate"] == 80.0
        assert july["top_category"] == "Food"

        # Check August summary & MoM comparison (spent 3000 vs 2000 = +1000, +50%)
        aug = next((m for m in data["months"] if m["year_month"] == "2026-08"), None)
        assert aug is not None
        assert aug["total_expense"] == 3000.0
        assert aug["mom_diff"] == 1000.0
        assert aug["mom_pct"] == 50.0

        # 4. Query specific month detail for August 2026
        res_aug = client.get("/api/analytics/monthly?year=2026&month=8")
        assert res_aug.status_code == 200
        aug_detail = res_aug.json()["selected_month_detail"]
        assert aug_detail["year_month"] == "2026-08"
        assert aug_detail["total_expense"] == 3000.0
        assert aug_detail["peak_day"]["day"] == 5
        assert aug_detail["peak_day"]["amount"] == 2000.0

        # Check category breakdown in August
        categories = {c["category"]: c for c in aug_detail["category_breakdown"]}
        assert "Food" in categories
        assert categories["Food"]["amount"] == 2000.0
        assert "Leisure" in categories
        assert categories["Leisure"]["amount"] == 1000.0

def test_voice_agent():
    with patch.dict(os.environ, {"DATABASE_PATH": TEST_DB}):
        # 1. Draft an expense voice command
        draft_res = client.post("/api/agent/voice", json={
            "transcript": "Spent 450 on pizza"
        })
        assert draft_res.status_code == 200
        draft_data = draft_res.json()
        assert draft_data["pending_action"] is not None
        assert draft_data["pending_action"]["amount"] == 450.0
        assert draft_data["pending_action"]["category"] == "Food"
        assert "Shall I confirm" in draft_data["spoken_response"]

        # 2. Confirm the drafted expense
        confirm_res = client.post("/api/agent/voice", json={
            "transcript": "Yes confirm",
            "pending_action": draft_data["pending_action"],
            "user_confirmed": True
        })
        assert confirm_res.status_code == 200
        confirm_data = confirm_res.json()
        assert confirm_data["should_refresh_data"] is True
        assert confirm_data["action_taken"]["type"] == "added"
        assert "Confirmed" in confirm_data["spoken_response"]

        # 3. Verify transaction was written to DB
        tx_list = client.get("/api/transactions").json()
        assert len(tx_list) == 1
        assert tx_list[0]["amount"] == 450.0

        # 4. Voice query balance
        balance_res = client.post("/api/agent/voice", json={
            "transcript": "What is my net balance?"
        })
        assert balance_res.status_code == 200
        assert "net balance is" in balance_res.json()["spoken_response"]
