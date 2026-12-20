

from __future__ import annotations

MESSAGES = {
    "card_invalid": "そのカードは選べません。画面を読み込み直してから、もう一度お試しください。",
    "card_unresolved": "この明細のカードを判定できないため、変更できません。",
    "card_mismatch": "取り込んだ明細のカードは変更できません。",
    "period_closed": "支払済みの月の明細は変更できません。",
    "outside_billing_period": "この利用日は、カードの請求の期間に当てはまりません。利用日を確かめてください。",
    "amount_sign_changed": "この明細は、画面を開いたあとに金額の符号が直されています。画面を読み込み直してから保存してください。",
    "usage_date_missing": "利用日の無い明細は、支払の月を決められないため変更できません。",
    "duplicate_in_request": "同じ明細が 1 回の保存に 2 度含まれています。画面を読み込み直してから、もう一度お試しください。",
    "advance_row_locked": "立替の明細は変更できません。",
    "row_moved": "この明細は、画面を開いたあとにほかの操作で移されています。画面を読み込み直してください。",
    "advance_not_refiled": "立替の明細は、共有と個人の間で移せません。",
    "shared_ledger_hidden": "共有の明細を表示しない設定のため、共有へは移せません。",
    "advance_needs_manual_row": "立替にできるのは、手入力の明細だけです。",
    "advance_already": "この明細は、もう立替になっています。",
    "advance_nothing_owed": "この金額では、立て替えた人のほかに負担する人がいません。",
    "payer_not_member": "立て替えた人が、この世帯のメンバーではありません。画面を読み込み直してから、もう一度お試しください。",
    "advance_whole_only": "立替の明細は 1 行だけ削除できません。立替ごと削除してください。",
    "display_settings_changed": "表示の設定がほかの操作で変わっています。画面を読み込み直してから、もう一度お試しください。",
    "category_exists": "同じキーのカテゴリがもうあります。",


    "category_invalid": "この費目は、次回からの費目に選べません。画面を読み込み直してから、もう一度お試しください。",
    "merchant_not_learnable": "この明細では、店の次回からの費目を決められません。",

    "notice_conflict": "この通知は、前に届いた同じ通知と内容が違うため、記録しませんでした。",
}


class Refusal(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(MESSAGES[code])
