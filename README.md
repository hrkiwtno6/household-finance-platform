# Household Finance Platform ｜ 共用と個人の支出を分ける家計簿

複数のカードを使っていると、月末に二つの作業が重なる。家計で負担する支出の仕分けと、利用通知を見て記録した金額が請求額と合うかの確認だ。これを日々の利用通知と月次の確定明細から処理するために開発した。

**[架空データで試す](https://hrkiwtno6.github.io/household-finance-platform/)**　·　[突合ロジックの実行例](RECONCILIATION.md)　·　[画面の実装](dashboard/src/app)　·　[API](jcb-api-server/src/modules)

![公開デモ。月次合計、カテゴリ別支出、明細ごとの共用・個人の切り替え](preview.png)

### まず試してほしいこと

4月18日の「緑のマルシェ」を共用から個人に切り替える。支出合計は36,060円のまま、共用分が28,700円から23,800円に変わる。月を切り替えたり、個人の明細だけを表示したりできる。変更はブラウザのメモリ内にだけ残る。

公開デモは操作を体験するために作った[静的な画面](docs)。本体のAngular画面は下記のソースで確認できる。実際のメールやカード情報の入力、認証、外部APIへの接続は不要。

## なぜ二段階で集計するのか

通知は早く届くが、請求明細とは利用日の表記や店名が一致しないことがある。明細の確定を待つと日々の仕分けが遅れ、両方を足すと二重計上になる。そこで、確定額と通知の対応関係を別々に扱う。

| 判断 | 実装で確認できること |
|---|---|
| 通知と明細を同じ形式で扱う | [金額と日付の正規化](finance-platform/src/transforms)で、返金の負数を保ちながら無効な金額を拒否する |
| 同日の一致を先に確保する | [突合処理](finance-platform/src/transforms/source_priority.py)で、日付の近い候補に同日分の通知を取られないようにする |
| 同額の候補が複数ある場合に備える | [照合候補の生成](jcb-api-server/src/modules/nl_reconciliation/matcher.py)と[確認画面](dashboard/src/app/metrics/nl-reconciliation-panel.ts)を分離する |
| 家計全体と個人負担を分ける | [負担額の配分](jcb-api-server/src/domain/shares.py)では、1円単位の端数を配り合計を保つ |

## 本体の構成

```mermaid
flowchart TD
  A[Gmailの利用通知] --> B[Python 取込処理]
  B --> C[原文の保持・項目の抽出]
  C --> D[取引の正規化]
  D --> E[集計・画面用データ]
  E --> F[(PostgreSQL / Supabase)]
  G[Angular ダッシュボード] -->|月次明細・仕分けの確認| H[FastAPI]
  H -->|突合・登録・集計の取得| F
```

- [Angular 21](dashboard) で支払予定、日別明細、利用分析、立替、カテゴリ管理などを実装。ルーティングの入口は [app.routes.ts](dashboard/src/app/app.routes.ts)。
- [FastAPI](jcb-api-server/src/main.py) は取引、世帯、明細の突合などを機能別に分けた。[認証処理](jcb-api-server/src/security)とデータへのアクセスを分離している。
- [データ基盤](finance-platform/src) は取込、変換、分類、集計の各段階を分け、元データから再処理できる構成にした。
- [DB設計](supabase/schema-reference.sql) はテーブル作成時の定義を抜粋した資料。現行DBを再現するマイグレーションではない。

## ローカルで動かす

### 1. 支出の仕分け画面

```sh
python -m http.server 8080 --bind 127.0.0.1 --directory docs
```

[localhost:8080](http://127.0.0.1:8080/) を開く。月の移動、区分の変更、絞り込み、初期化ができる。

### 2. 突合とテスト

Python 3.10以上の標準ライブラリのみで動く。通知だけの行、返金、日付ずれ、同額決済、別口座、異なる利用者の混在などを検証する。

```sh
python demo.py
python -m unittest -v
```

### 3. FastAPIのローカル実行例

仮想環境で次を実行し、[APIドキュメント](http://127.0.0.1:8000/docs) を開く。架空の明細を照合する `/api/reconciliation` と、本体の割り勘処理を呼ぶ `/api/split?yen=1001&people=2` を試せる。静的画面とは独立している。

```sh
python -m pip install -r requirements-demo.txt
python check_api.py
python -m uvicorn demo_api:app --host 127.0.0.1
```

### 4. Angular本体のビルド

```sh
cd dashboard
npm install
npm run build
```

Node.js 24 でビルドを確認。実運用の画面を使うには認証・API・DBの設定が別途必要となる。

## 開発と公開の方針

個人開発で課題の整理、UI、API、データモデル、運用を担当。Issueに期待する動作と検証方法を記載し、Claude CodeやCodexを使って実装やテスト作成を進めた。たとえば突合処理では、同日の候補を先に確保すること、1件の通知を使い回さないことを[回帰テスト](test_demo.py)で確認できる。

公開版は個人利用環境から分離している。実データ、世帯固有のルール、給与明細の専用処理、接続設定、認証情報、運用履歴は含めていない。クラウド側の設定や投入データを再現する手順も対象外とした。
