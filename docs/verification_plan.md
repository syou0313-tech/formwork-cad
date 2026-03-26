# 厳格稼働検証計画書 (Production Readiness Verification Plan)

## 目的

AI自動解析機能（API）の実装を待たずに、**「データ登録済み状態からの積算・編集システム」** が完全に稼働することを証明する。
「AI入力」をPythonスクリプトで厳密にシミュレートし、それ以降の全工程（UI操作、バックエンド計算、DB保存）を監査する。

## 検証フロー (The Pipeline)

以下の順序で実行し、全てのステップで成功判定（Exit Code 0 & ログ監査）が出た場合のみ「完全稼働」と認定する。

| Phase | Action | 役割 | 成功判定基準 |
| :--- | :--- | :--- | :--- |
| **0** | **System Reset** | 環境の完全初期化 | Dockerコンテナ再起動、DBリセット完了。 |
| **1** | **AI Simulation (Data Seeding)** | `register_analyzed_project.py` を実行し、"新栄1丁目" プロジェクトを登録。これが「理想的なAI出力」の代用となる。 | プロジェクト登録成功ログ。<br>Grid/Member数が期待値通りであること。 |
| **2** | **Validation of Seed Data** | 投入されたデータが計算可能な状態（閉じた立体、整合性のある座標）かを確認。 | 無効なGeometryが0件であること。 |
| **3** | **Integrated Operation (E2E)** | ブラウザ(Playwright)でログインし、**UIから「積算実行」ボタンを押下**。完了まで待機する。 | 計算完了のToast表示。<br>ブラウザテストのPASS。 |
| **4** | **Post-Calculation Audit** | 計算後の実データベースを監査し、積算結果の数学的整合性を証明する。 | **干渉残存**: 0箇所<br>**未計算部材**: 0件<br>**不正な体積**: 0件 |

## 実行責任者

スクリプト `master_verification.py` が全権限を持ち、このフローを統括制御する。
人間（ユーザー）は、このスクリプトの最終出力（Pass/Fail）のみを確認する。
