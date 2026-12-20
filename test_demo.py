import unittest
from dataclasses import replace
from decimal import Decimal

from demo import example, reconcile, row
from transforms.normalize_amount import normalize_amount
from warehouse.monthly_rollup import build_monthly_cashflow


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.notice = row("N1", "2025-04-02", "100")
        self.charge = row("S1", "2025-04-02", "100")

    def test_only_statement_rows_enter_settled_total(self):
        plan = example()
        self.assertEqual([x.transaction_id for x in plan.mail_only], ["N3"])
        self.assertEqual([x.date_offset_days for x in plan.outcomes], [0, -1, None])
        totals = build_monthly_cashflow([x.csv_record for x in plan.outcomes])
        self.assertEqual((totals[0]["amount"], totals[0]["transaction_count"]), ("1800", 3))

    def test_exact_match_takes_priority_over_earlier_row(self):
        other = row("S2", "2025-04-01", "100")
        plan = reconcile([self.notice], [other, self.charge])
        self.assertEqual([x.date_offset_days for x in plan.outcomes], [None, 0])

    def test_matching_window(self):
        for day, expected in [(5, -3), (6, None)]:
            plan = reconcile([self.notice], [row("S2", f"2025-04-0{day}", "100")])
            self.assertEqual(plan.outcomes[0].date_offset_days, expected)

    def test_competing_notices_are_traceable(self):
        second = row("N2", "2025-04-02 13:00:00", "100")
        plan = reconcile([second, self.notice], [self.charge])
        self.assertEqual(plan.mail_only, (second,))
        self.assertEqual(len(plan.outcomes[0].competing_mails), 2)

    def test_distinct_accounts_currencies_and_signs(self):
        for change in [dict(account_id="other"), dict(currency="USD"), dict(amount=Decimal("-100"))]:
            plan = reconcile([self.notice], [replace(self.charge, **change)])
            self.assertEqual(plan.mail_only, (self.notice,))

    def test_mixed_owners_are_rejected(self):
        with self.assertRaises(ValueError):
            reconcile([self.notice], [replace(self.charge, owner_user_id="other")])

    def test_duplicate_input_is_rejected(self):
        with self.assertRaises(ValueError):
            reconcile([], [self.charge, self.charge])

    def test_invalid_amounts_are_rejected(self):
        for invalid in ("NaN", "Infinity", "1E5", ""):
            with self.assertRaises(ValueError):
                normalize_amount(invalid)
