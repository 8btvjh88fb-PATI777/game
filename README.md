# IRBANK Daily Monitor

IRBANKのページ変化と保有・監視銘柄の指標をチェックし、買い候補・利確・損切り検討を通知する日次バッチです。

## 構成ファイル

- `data/portfolio.csv` : 監視・保有銘柄の台帳
- `scripts/run_daily.py` : 取得・差分比較・シグナル判定・Slack通知スクリプト
- `.github/workflows/irbank_daily.yml` : 平日 19:30 (JST) 実行の GitHub Actions 定義

## セットアップ手順

1. 解凍したフォルダ一式を GitHub リポジトリのルートに配置して push します（`.github` と `.gitignore` も含めてください）。
2. リポジトリの **Settings > Secrets and variables > Actions** で `SLACK_WEBHOOK_URL` を登録します（未設定の場合はログ出力のみ）。
3. **Actions > IRBANK Daily Monitor > Run workflow** で初回テストを実行します。
