export const UI_COPY = {
  app: {
    eyebrow: '共有支払い管理',
    title: '支払い管理',
    description: 'カード明細を整理して、共有と個人の支払いを確認できます。',
    depositReminder: '10日までの入金額を確認してください。',
  },

  nav: {
    view: '確認',
    manage: '管理',
    refreshing: '更新中...',
    overview: '支払い予定',
    shared: '共有',
    personal: '個人',
    trend: '月別推移',
    metrics: '利用分析',
    users: 'ユーザ管理',
    aiChat: 'AIに相談',
    review: '明細確認',
    categories: '仕分けルール',
    backToOverview: '← 支払い予定に戻る',
  },

  status: {
    pending: '未確定',
    unsaved: '未保存',
    confirmed: '確定',
    reviewed: '確認済み',
    unreviewed: '未確認',
    needsReview: '要確認',
    excluded: '対象外',
  },

  summary: {
    sharedTitle: '共有支払い',
    personalTitle: '個人支払い',
    monthlyTotal: '利用額',
    lastMonth: '前月実績',
    monthDiff: '前月差',
    depositTitle: '今月の入金先',
    depositHint: '誰がどこに入れるか',
    settlement: '精算目安',
  },

  person: {
    you: '自分',
    partner: 'パートナー',
  },

  overview: {
    eyebrow: '支払い概要',
    title: '支払い管理',
    heroTitle: '共有と個人の支払いを、ひと目で整理。',
    heroDescription: 'カード明細をもとに、月ごとの利用額・精算目安・仕分け状況を確認できます。',
    previousMonth: '前の月',
    nextMonth: '次の月',
  },

  shared: {
    eyebrow: '共有',
    title: '共有支払い',
    description: '共有として仕分けされたカード利用を確認できます。',
  },

  personal: {
    eyebrow: '個人',
    title: '個人支払い',
    description: '個人として仕分けされたカード利用を確認できます。',
  },

  trend: {
    eyebrow: '月別推移',
    title: '利用額の月別推移',
    description: '共有と個人の利用額を月ごとに比較できます。',
    sharedLatest: '共有',
    personalLatest: '個人',
    selectedMonthTransactions: '明細',
    selectedMonthDescription: '月を選択すると、その月の明細を確認できます。',
  },

  analytics: {
    eyebrow: '日別分析',
    heatmapTitle: '日別利用額',
    heatmapDescription: '日別の利用額を濃淡で確認できます。',
    low: '少ない',
    high: '多い',
    total: '合計',
  },

  ledger: {
    eyebrow: '明細',
    title: '利用明細',
    description: 'カード利用の明細を一覧で確認できます。',
    searchPlaceholder: '明細を検索',
    countLabel: '件',
    saveScopeChanges: '明細の変更を保存',
    pendingChanges: '件の未保存変更',
    originFilter: '登録元で絞り込み',
    unclassifiedOnly: '未分類・要確認だけ',
    unclassifiedMark: '要確認',
    origins: {
      all: 'すべての登録元',
      import: '取込（メール・CSV）',
      manual: '手動登録',
      receipt: 'レシート読取り',
      advance: '立て替え',
    },
    columns: {
      date: '利用日時',
      merchant: '利用先',
      category: 'カテゴリ',
      method: '判定方法',
      card: 'カード',
      amount: '金額',
      scope: '利用区分',
      status: '状態',
    },
  },

  review: {
    eyebrow: '明細確認',
    title: '明細の仕分け確認',
    description: '未仕分けの明細を確認し、支払い区分とカテゴリを設定できます。',
    scope: '利用区分',
    category: 'カテゴリ',
    method: '判定方法',
    status: '状態',
    rememberForMerchant: 'この店は次回からこの費目にする',
    actions: {
      save: '保存',
      confirm: '確定',
      edit: '編集',
      applyAll: 'すべてに適用',
      reviewItems: '対象明細を確認',
    },
    methodValues: {
      rule: 'ルール判定',
      ai: 'AI',
      manual: '手動設定',
    },
    scopeValues: {
      shared: '共有',
      personal: '個人',
      partner: 'パートナー',
      excluded: '対象外',
    },
  },

  categories: {
    eyebrow: '仕分けルール',
    title: 'カテゴリ・仕分けルール',
    description: '支出カテゴリと自動仕分けルールを管理できます。',
    addCategory: 'カテゴリを追加',
    categoryName: 'カテゴリ名',
    rule: 'ルール',
    save: '保存',
    delete: '削除',
  },

  common: {
    cancel: 'キャンセル',
    changesSaved: '変更を保存しました。',
    saveFailed: '変更の保存に失敗しました。',
    storedAmountRefused: 'この明細の金額は保存できない値（0 円など）のため、カテゴリだけを保存できません。✎ で金額を直してから保存してください。',
    storedMerchantRefused: 'この明細の利用先は保存できない値（空・101 文字以上など）のため、カテゴリだけを保存できません。✎ で利用先を直してから保存してください。',
    storedAmountAndMerchantRefused: 'この明細の金額と利用先は保存できない値（0 円・空など）のため、カテゴリだけを保存できません。✎ で金額と利用先を直してから保存してください。',
    rowsMovedByOthers: '利用区分がほかの人に変更されています。最新の状態を読み込みました。',
    loadingTransactions: '明細を読み込んでいます…',
    noTransactions: '該当する明細はありません',
    noTransactionsForDay: '明細はありません',
    empty: 'データなし',
  },
} as const;
