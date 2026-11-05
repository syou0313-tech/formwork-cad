# 合成データによる隔離バックアップ・復元検証

**結果: 合成 DB・原本・承認根拠の別 DB 復元は成功。実 dev / 本番配置の復元受入は未実施。** 実案件 DB dump、実図面のコピー、実環境の置換は行っていない。

## 実施結果

実行結果は `restore-result.json`。完了実行は 23.12 秒。以下の条件を assert して終了 0 を確認した。

| 対象 | 入力 / 操作 | 照合結果 |
|---|---|---|
| DB schema | 空の専用 source に正規 `alembic upgrade head` | `alembic_version` を含め復元前後一致 |
| 部材 | 合成 3 部材、うち人手ロック 1 件 | UUID 集合・保存数量・係数適用前の値・ロック・図面出所が完全一致 |
| 承認 | 実 `approve_project` 関数を専用 DB 上で呼び、安全率 1.1 で承認 | 承認ロック 3 件、提出版 snapshot 1 件、状態 approved を保持 |
| 計算根拠 | 3 件の合成保存根拠（数量精度の oracle ではない） | JSON 入力・保存出力・規則名・理由を含む全行 hash 一致 |
| DB 全体の対象行 | projects / floors / members / grids / drawings / calculation_reasons / snapshots / operation_logs / alembic_version | 9 テーブルの全行 canonical JSON SHA-256 一致。grids は両側 0 件 |
| 図面 | 合成 PDF 2 頁と PNG 1 枚 | 台帳ごとの相対 path と原本 SHA-256 一致（2 原本） |
| 視覚照合 | 原本から `DrawingService.page_png` で再生成 | 3 頁の PNG SHA-256 が復元前後一致 |
| 派生 cache | `.view.png` / `.thumb.png` を tar から除外 | 原本だけから再生成して一致 |
| DB のみ復元 | target の原本保管先を空のまま照合 | FileNotFoundError で失敗。ファイル未復元を成功にしない |
| 非空 DB への重複復元 | `psql -v ON_ERROR_STOP=1 --single-transaction` で再流入 | 非 0 で停止。再照合で target 全状態が変更されていないことを確認 |

`restore-source.json` / `restore-target.json` は本試験で生成した合成業務データだけの比較記録。実アカウント・認証値は読み取っていない。seed のユーザーは `.invalid` メール・無効化状態・ログイン不能な固定文字列で、HTTP ログインは行っていない。

## 対象の隔離

- network: `cad-completion-20261006`、Docker Internal=true を確認。
- DB container: `cad-completion-db-20261006`、network alias `auditdb`。
- source: `formwork_restore_source_20261006`。
- target: `formwork_restore_target_20261006`。
- アプリコード: `backend/src` と `backend/alembic` を read-only mount。
- backend 実行: `formwork-cad-backend:latest` の依存を使用し、read-only rootfs、cap-drop=ALL、no-new-privileges、ホストと同じ非特権 UID。
- ファイル: このフォルダの `synthetic-restore-work/source-uploads` と `target-uploads` だけを各 `/app/uploads` へ mount。実 `backend/uploads` は mount しない。
- 設定: test 専用 DB URL、使用しないダミー署名値・AI 値、存在しない専用 Redis 名を明示。`.env` や稼働コンテナの環境値は読まない。AI / Celery の外部処理を呼ばない。

source / target 名は script 内の allowlist に固定し、実 DB 名を渡せない。通常の再実行は非空 DB / 既存証跡を拒否する。稼働 DB の DROP や上書き処理は実装していない。

## 既存運用手順との関係

正典は [backup-restore.md](../../backup-restore.md) と `scripts/db_backup.sh`。DB と図面原本を組にする、gzip 完全性・dump 終端・members 定義を確認する、台帳の 1 件ずつが archive にあるか調べる、復元先を空にする、ON_ERROR_STOP を付ける、復元数量と視覚トレースを比較するという条件を今回の試験へ適用した。

既存 `db_backup.sh` は dev/prod の運用 DB を固定で参照し、保存世代の削除も行うため、今回そのまま実行していない。合成専用 script で実 `pg_dump` / gzip / tar / `psql` と現行承認・図面サービスを使った。既存 cron、運用保管先・保持世代、実配置のスナップショット、暗号鍵、災害時の OS / volume 再構築が検証済みになったわけではない。

図面は合成 PDF / PNG のみで、実案件の大容量図面・全形式・複雑な PostGIS 形状や実ユーザー認可・実際の提出様式をこの復元試験の成功へ含めない。

## 再現と証跡

実行前に、上記 Internal network と alias、拡張のみを持つ空 source / target DB を用意する。既存 DB を消して準備しない。対象名や専用保管先が既にある場合は担当者が内容を確認し、新しい検証を計画する。

```bash
cd /home/syou/Projects/formwork-cad
python3 docs/verification/2026-10-06-product-completion/run_restore_verification.py
```

実装は `run_restore_verification.py`（隔離/backup/restore/照合）と `restore_fixture.py`（合成 seed・実承認処理・台帳/原本/頁照合）。初回はテスト用設定不足で停止し、次に Python import path、非特権 UID の設定を修正した。migration 後・fixture 作成前の再開は source の空状態を確認し、指定合成案件だけの seed 準備状態から続けた。これらの準備失敗は製品の復元成功に数えない。最終 script は修正済みの設定を含む。

| 証跡 | 内容 |
|---|---|
| `restore-result.json` | 最終判定、件数、比較範囲、backup hash |
| `restore-source.json` / `restore-target.json` | 全対象行 hash、保存数量/ロック、原本/再生成画像 hash |
| `restore-schema.log` / `restore-seed.log` | migration 確認、合成承認状態 |
| `restore-database.log` / `restore-verify.log` | DB 復元と原本復元後の照合 |
| `restore-missing-files.log` | DB のみ復元では失敗すること |
| `restore-nonempty-rejected.log` / `restore-after-rejected.log` | 重複 restore の停止と状態保持 |
| `synthetic-restore-work/synthetic-database.sql.gz` | 合成 DB だけの dump |
| `synthetic-restore-work/synthetic-uploads.tar.gz` | 合成原本 2 件だけの archive |

## 検証済み frontend image の別コンテナ起動

`formwork-cad-frontend:verified-refinement-20261006` を新規 `cad-completion-frontend-restore-20261006` として **network none / ポート公開なし / 実 dev の置換なし**で起動した。

- image ID: `sha256:1f43f0f45d82176094cac5ddb0ab36b050193119b3bc15685637106cc6886f97`。
- build ID: `o74fX0MXYGp9DpFStnS2G` と一致。
- コンテナ内部の `http://127.0.0.1:3000/login`: HTTP 200、HTML を確認。
- 専用コンテナだけを検証後に削除。イメージ・タグ・実 dev container は保持。

詳細は `frontend-image-restore.json`。これは保持済み image から frontend のプロセスとログイン画面を再起動できる証拠であり、DB を含むフルスタックや実認証の復旧試験ではない。前回（product-refinement）の反映直前版を確保できなかった事実は変わらない。今回（product-completion）の反映直前版は上記の保持済み image であり、今回の復旧点として使用できる。

## 残る実配置の受入

実配置の復元は、対象環境、退避先、容量、同一世代 DB/原本、鍵を別管理で復旧できること、停止可能時間、承認版と部材別数量の比較表を具体化してから、別環境への試し復元を行う。今回は実 DB dump・原図面 copy・稼働環境の停止/置換を推測で実行する範囲に含めていない。これらの対象指定と利用承認がない状態を「運用復元受入済み」とは報告しない。
