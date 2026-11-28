# 優先表 順 0 の片付け（旧版の削除 195 件）の反映の 1 枚（2026-11-28・第 144 回・完成の条件 5）

**状態: 全検証が緑・予行が合格（第 144 回に反映）。**

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `b8b1441`（旧版の削除 195 件だけ・第 143 回）と同じ。公開中は `d9e370d`（2026-11-28 12:06・製品のコードは `a2c5e01`）。早送りで統合できる。
- 消した物: ルートの SQLite 時代の旧版（`docker-compose.yml`・`Dockerfile`・`requirements.txt`・`DOCKER_GUIDE.md`・`alembic/`・`tests/`・`scripts/` の 32 本）、`.agent/`、`docs/archive/` の 39 件、`frontend/js`・`css`・`src/core`・`src/modules` などの旧画面、`backend/src/prompts/` 11 本とそれを使う `backend/scripts/` 3 本など。**どこからも import・呼び出しされていない物だけ**（第 143 回に grep で確かめた）。
- 残した 11 件（今も使われている）: cron が呼ぶ `scripts/db_backup.sh`・`ngrok_url_check.sh`、復旧の手順が呼ぶ `scripts/backup_mirror.py`、取込と計算が import する `backend/src/services/coordinate_resolver.py`、試験のある `column_height_service.py`、守りの担当の持ち場の `src/core/exec_env.py`・`src/db/migrate_safety.py`・`migrate_snapshot.py`、包みの `src/__init__.py`・`core/__init__.py`・`tasks/__init__.py`。
- DB の移行 0・依存 0・compose の定義 0（消したルートの `docker-compose.yml` は公開のスタックが使わない旧版。公開は `docker-compose.dev.yml`）。`scripts/` は消した 32 本だけ（plan の `ALLOWED_SCRIPTS` に名指し）。API・処理担当のイメージ（`sha256:e5638468…`）は替えない（コードの早送り＋起動）。画面のイメージは消したファイルを除いて作り直す（`formwork-cad-frontend:p0clean-b8b1441`）。

## 顧客に見える所

- 無し（数量・画面・帳票とも変わらない。消した物は動いている製品から使われていない）。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 27.2 秒）＋画面の入れ替え。
- 戻し方: コードを `d9e370d` に、画面を `formwork-cad-frontend:p0-a2c5e01`（`sha256:b4bb7ef1…`）に戻す（道具の戻しの手順）。DB の移行が無いので、DB はそのまま。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/p0clean-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/p0clean-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 証拠

| 確かめ | 結果 |
|---|---|
| 全体試験（隔離・2 組・第 143 回 `p0clean`・12:12。`c84219f` に削除を足した commit 前の作業ツリー。`c84219f..b8b1441` の `backend`・`frontend`・`scripts` の差は削除 100 件だけ） | 6,953 passed・2 skipped・1 xfailed・終了値 0・基準 6,956 件と一致（2,385 秒・`~/reports/autorun/formwork-cad/predeploy-backend-p0clean/full1/`） |
| 画面の 7 段（install〜build・`b8b1441`） | すべて終了値 0（型検査・audit・lint・試験 1,495 passed／5 skipped・build `formwork-cad-frontend:p0clean-b8b1441` = `sha256:9436bdb8…`） |
| 予行（`d9e370d` → `b8b1441` → 戻し・毎日 12:00 の退避・`rehearsal-result.json`） | **8 項目すべて合格**（DB の版不変・移行なし・起動と帳票で表が不変・帳票すべて 200・処理担当の応答・反映で帳票の数量不変・戻しで帳票同一・Redis 経由の往復） |
