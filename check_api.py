"""Run with python check_api.py after installing requirements-demo.txt."""
from fastapi.testclient import TestClient
from demo_api import app

with TestClient(app) as client:
    assert client.get("/").status_code == 200
    assert client.get("/api/split").json()["shares"] == [501, 500]
    assert client.get("/api/split?people=0").status_code == 422
    result = client.get("/api/reconciliation").json()
    assert result["unmatched"] == ["N3"]
    assert result["totals"][0]["amount"] == "1800"
    for people in range(1, 11):
        shares = client.get(f"/api/split?yen=9251&people={people}").json()["shares"]
        assert sum(shares) == 9251 and max(shares) - min(shares) <= 1
print("Local API checks passed")
