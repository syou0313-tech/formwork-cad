# formwork-cad

型枠数量の積算を行う自社製品。FastAPI/PostGIS/CeleryとNext.js/Three.js/Fabric.jsを使用する。他案件のコードや顧客データを混ぜない。

## この案件で守ること

- 積算式・単位・丸め・控除条件を変更する時は、計算根拠と独立した期待値を照合する。AI抽出候補、人が確認した入力、式による計算結果を区別する。
- 未確認・不足・対象外を数量ゼロや確定済みに置き換えない。集計や帳票でもその状態を保持する。
- 計算根拠の監査記録を保持する。スキーマ変更はAlembic、API→service→DBの既存構造、フロントは既存APIクライアントとstoreを使う。
- DB由来の座標や計算値を直接上書きする前に、モデルとトリガの更新経路を確認する。
- DockerはWSLのdocker-ceを使う。稼働環境へ反映する場合、backendとCelery workerのコード版が揃っていることを確認する。単なるファイル編集ごとの再起動は不要。
- 未コミット作業がある場合、HEADが現在の実装を表すとは限らない。別worktreeで続きを始める前に必要な差分の所在を確認する。

## 必要な時だけ読む資料

| 作業 | 入口 |
|---|---|
| 継続・現在の状態 | `HANDOFF.md` の先頭の最新項目、必要なら `CURRENT_PLAN` と対象の検証記録 |
| 数量計算の意味 | `docs/formwork_calculation_explanation.md` と対象service・test |
| 底受けの扱い | `docs/bottom-formwork-area.md` |
| 2D/3Dの位置・選択 | `docs/anchor-system-design.md` とstore・対象canvas |
| 開発環境 | `docker-compose.dev.yml`、`DOCKER_GUIDE.md` |
| 必須CIチェック | `.github/workflows/ci.yml` |

`CLAUDE.md`、過去Sprint、全履歴を一律に読む必要はない。現行の要件と実コードが食い違えば、根拠を確認してから変更する。

## 検証の入口

- Frontend: `frontend/` で `npm test -- --run <対象>`。型検査はCIの手順を参照する。
- Backend: `backend/` で `pytest tests/<対象>`。事前に `tests/conftest.py` とテストDBの接続先・初期化動作を確認し、利用者DBで走らせない。
- コンテナを使う場合は該当checkoutがマウントされているか確認する。既存container名・port・DBを並行worktree間で共有しない。
- 数量変更は独立期待値、取込・再計算はworker経路、画面変更は対象状態と保存後の表示を検証する。無関係な全件実行や100%カバレッジは一律の完了条件にしない。
