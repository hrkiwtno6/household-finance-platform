"""Local, synthetic examples only. Never opens a production connection."""
from pathlib import Path
import sys
from fastapi import FastAPI, Query
from fastapi.staticfiles import StaticFiles

from demo import example
from warehouse.monthly_rollup import build_monthly_cashflow

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "jcb-api-server"))
from src.domain.shares import equal_shares

app = FastAPI(title="Household Finance | local sandbox", swagger_ui_parameters={"tryItOutEnabled": True})


@app.get("/api/reconciliation")
def reconciliation():
    """Trace three fictional statement rows and list unmatched notices."""
    plan = example()
    return {
        "rows": [
            {"statement": m.csv_record.transaction_id,
             "notices": [n.transaction_id for n in m.mail_candidates],
             "offset_days": m.date_offset_days, "reason": m.reason}
            for m in plan.outcomes
        ],
        "unmatched": [n.transaction_id for n in plan.mail_only],
        "totals": build_monthly_cashflow([m.csv_record for m in plan.outcomes]),
    }


@app.get("/api/split")
def split(yen: int = Query(1001, ge=1, le=999999), people: int = Query(2, ge=1, le=10)):
    """Use the app's share allocation rule without losing remainder yen."""
    return {"yen": yen, "shares": equal_shares(yen, people)}


app.mount("/", StaticFiles(directory=ROOT / "docs", html=True), name="demo")
