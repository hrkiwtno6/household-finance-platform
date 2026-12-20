"""Offline example. All rows are invented for this demonstration."""
from core.models import CanonicalTransaction
from transforms.normalize_amount import normalize_amount
from transforms.normalize_date import normalize_date
from transforms.source_priority import build_reconciliation_plan
from warehouse.monthly_rollup import build_monthly_cashflow


def row(ref, date, amount, category="食費", account="demo"):
    return CanonicalTransaction(
        transaction_id=ref, source="notice" if ref.startswith("N") else "statement",
        account_id=account, account_name="Demo", occurred_at=normalize_date(date),
        merchant_name="Sample Shop", amount=normalize_amount(amount), currency="JPY",
        category=category, cashflow_group="expense", source_record_id=ref,
    )


def reconcile(notices, statement):
    """Inputs belong to one owner. A statement row is authoritative."""
    if len({item.owner_user_id for item in notices + statement}) > 1:
        raise ValueError("separate owners before matching")
    for batch in (notices, statement):
        if len({item.source_record_id for item in batch}) != len(batch):
            raise ValueError("duplicate source record")
    return build_reconciliation_plan(notices, statement, {
        "card_id": "demo",
        "match_key": ["account_id", "date", "amount", "currency"],
        "near_date_window_days": 3,
    })


def example():
    notices = [
        row("N1", "2025/04/02 12:00", "1,200円"),
        row("N2", "2025/04/03 20:00", "¥800"),
        row("N3", "2025/04/07 08:00", "500"),
    ]
    statement = [
        row("S1", "2025-04-02", "1200"),
        row("S2", "2025-04-04", "800"),
        row("S3", "2025-04-06", "(200)"),
    ]
    return reconcile(notices, statement)


if __name__ == "__main__":
    plan = example()
    for match in plan.outcomes:
        notice = match.mail_candidates[0].transaction_id if match.mail_candidates else "—"
        print(f"{match.csv_record.transaction_id} ← {notice}  {match.reason}")
    print("未突合の通知:", [item.transaction_id for item in plan.mail_only])
    for group in build_monthly_cashflow([m.csv_record for m in plan.outcomes]):
        print(f"{group['month']} {group['category']}  {group['transaction_count']}件  {group['amount']}円")
