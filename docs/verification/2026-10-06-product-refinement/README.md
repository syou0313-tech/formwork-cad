# 製品精査の継続: 開口・帳票・操作性

確認日: 2026-10-06（ユーザー環境のJST日付）。
ユーザー回答「基準案件は未定。まず対応範囲と合格条件を固める」に従う。
既存100ten・UI簡素化の継続であり、[10/4の受入条件と競合比較](../2026-10-04-product-readiness/README.md)を引き継ぐ。
60点は仮定であり、今回の修正を根拠に完成点数を算出しない。

## 製品判定

**担当者の独立検算を伴う積算支援として検証中。無検算で提出数量を確定する製品としての合格・精度保証は未達。**
部材別にどの条文・入力条件を確認したかは[規則検証表](rule-coverage.md)を正典とする。
基本RC部材の式、保存・出力、画面回帰が通っても、全条文・複雑形状・現行AIの実図面認識を保証しない。
基準案件未選定、FGB底面/内法入力、一般接続1㎡の丸め判定、開口の箇所数と配置の区別が残る。
初見実務者の完走、実提出様式の受入、実配置のバックアップ復元も別の合格条件である。

## 再現して修正した問題

| 問題 | 修正前の独立例 | 修正内容 |
|---|---|---|
| 壁・床板のコンクリート体積が開口で減らない | 5×3×0.2、1×2開口で3.000m³。期待2.600m³ | 対象開口面積×厚さを1回控除。円形area、案件閾値、底面不要でも適用 |
| 過大開口が正常値として扱われる | 部材面積より控除面積が大きい入力 | 既存has_error/needs_review経路へ渡す。エラー保存の0と正常な全面開口の0を区別 |
| 要確認理由の保存が失敗する | 255文字列へ500文字まで保存してDB例外 | 列制約に合わせ255文字へ制限。超過理由を先頭に残す |
| 外周小口includeで開口見込も計上する | 1×2開口の壁両面は4.00㎡減るべきところ3.20㎡減 | STANDARDだけ、開口に含まれる切断面を元の外周面と区別して除外。除外面積を根拠へ保存 |
| 複数開口の2個目が切除されない | 2㎡と1㎡の開口で壁B=27.20㎡。期待25.20㎡ | 開口専用の差分処理で中間solidを保持。計算失敗を成功として続行しない |
| MLIT明細と階別・種別集計の丸めが違う | 承認後1.375㎡×2が明細2.76㎡、集計2.75㎡ | 明細と同じ部材単位の丸めを先に行って集計。保存生値・係数適用は変更しない |
| 認証refreshの無応答が進捗監視を止める | 状態GETにtimeoutがあっても共通refreshが無期限 | refreshにも15秒timeout。同時401は1要求にまとめ、失敗後の再試行を確認 |
| 1366/1440幅で操作名が文字単位に折り返され、右パネルも画面外になる | 中央mainの最小幅と単一行の操作群 | mainのmin-widthを解放し、操作群を折り返す。ラベル幅を保ち、表を広げる操作を維持 |
| 表の見出しと値が違う列位置になる | 1366幅で「幅」の見出しX=494、値X=538/545 | TanStack列幅を見出し/行へ共通適用し、横スクロールを同期。縦の仮想描画は維持 |

数量の基準は[公共建築数量積算基準R5](https://www.mlit.go.jp/common/001178206.pdf)の第4編第2章第2節1(1)4・1(2)3。
今回の型枠/体積の保存桁と集計順は製品の契約であり、すべての公共提出書式にそのまま適合するという主張ではない。

Bの規則世代は `geometry-v5-mlit-contacts-opening-reveals`。古いキャッシュを明示再計算時に再利用しない。
見込の面被覆は、開口境界を一度展開し、bbox候補と同一平面を確認した上で2D投影面積から判定する。
当初のSFCGAL面×solid交差は円形で数分かかり、面×面へ変えた段階でもゼロ長LineString例外を再現した。
この経路を採用せず、平面判定とGEOS交差へ置き換えた後の円形単独は26.05秒で合格（`opening-circle-projection.log`）。
円は128分割の近似形状と最終丸めを含むため、独立した厳密円との絶対許容差0.01㎡を明記する。
手動/承認ロックの値を勝手に解除しない。開口位置の重複・部材外入力をすべて検出する機能は追加していない。
見込の除外はSTANDARD限定で、NETは単一矩形開口の代表例B=28.0㎡を維持した。共通の開口形状で第2控除を失う不具合の修正はNETにも及ぶため、NET全体の数量不変とは言わない。
WS-G保留パッチ、API/DBスキーマ、依存パッケージは変更しない。

## 検証証拠

| 対象 | 結果と証拠 | 解釈 |
|---|---|---|
| 開口体積/保存 | 修正前5 failed /5 passed (`rule-acceptance-before.log`)、体積関連126 passed /2 deselected (`rule-volume-final.log`) | 2除外はその時点で別担当だったB見込。全体合格ではない |
| 根拠とB見込の初期統合 | `rule-all-after.log`: 25 passed | 大開口・外周小口include/excludeを含む。最終境界試験は下記に記載 |
| 実出力・承認・手動ロック | 3 failed /2 passed → 関連166 passed → 最終新規6 passed (`exports-before/after/final.log`) | 汎用Excel/PDF、監査PDF、MLIT明細/階別/種別を実際に生成し数値を読取。保存行版・根拠不変も確認 |
| 認証通信境界 | 2 failed /5 passed → API/監視17 passed (`auth-refresh-before/after.log`) | axios境界のunit試験。実ログインsessionの障害試験ではない |
| 浮動小数境界 | 0.9㎡×10=9㎡の正当な全面開口が要確認になる2件を再現→規則27 passed (`rule-float-before/after.log`) | 超過判定だけに1e-9㎡の許容を設け、数値誤差で入力エラーにしない |
| B開口の境界 | 最終9 passed /30.14秒 (`opening-reveal-final.log`) | 小開口、複数、円形、別壁所属、外側接触、NET代表例、正当な全面開口を照合 |
| 面被覆の数学 | 9 passed (`coplanar-overlap-final.log`) | X/Y/Z、斜面、平行離隔、非同一平面、辺接触、穴付き面を独立値と照合 |
| 開口計算の失敗停止 | 2 passed (`opening-failure-final.log`) | バッチ/非バッチ両経路で欠損形状を例外にし、既存B=99・hash未設定・根拠未生成を保持 |
| frontend | 171 passed /5 skipped、lint/build終了0 | 候補/開発反映後それぞれ21状態＋3スクロール。[画面証跡と制約](frontend-verification.md) |
| 固定364部材 | `fixed-364-result.json`: 11判定成功、部材別A/体積不一致0 | A 11,607.07㎡、B 11,462.59㎡、体積5,967.848m³。実devコピー・現行AI認識・施工正解ではない |

backend全体実行は **1,732 passed /2 failed /1 skipped /1 warning、938.58秒、終了1**（`backend-full.log` / `backend-full-run.json`）。
実行前後の466ファイルのSHA-256は一致した。失敗2件は `test_org_scope.py` の生SQL監査台帳で、開口専用差分SQLへの変更に伴う指紋更新漏れと旧項目の残存を検出したもの。
更新対象の壁IDは、変更前後とも同じ `wall_op_sql` の `WHERE f.project_id=:project_id` で限定されることを再確認した。監査走査を緩めず、理由と指紋だけを更新した後、組織境界ファイル全体は **34 passed /20.33秒、終了0**（`org-scope-after.log`）。
rootの466ファイル再照合でも変更は `test_org_scope.py` の台帳だけ（`backend-root-final-source-check.json`）。製品コードが不変なため全体をもう一度回さず、全体実行と台帳訂正後の再検証を組み合わせた結果として記録する。一括全件成功とは表現しない。
1 skipは実案件baseline用の案件が空primary DBに存在しないため（`test_baseline_snapshot.py:443–471`）。警告本文は実行引数 `--disable-warnings` で抑止され、既存pytest.iniもDeprecationWarning/UserWarningを除外するため、無警告の証明にはしない。
既存の警告や実案件不在によるskipを消して合格と数えない。18:45 UTCの初回開始は最終ソース編集中と重なったため約6%で停止し、`backend-full-aborted-184519.log` 等へ保全した。中断回を合否件数に含めない。

固定364の元データSHA-256は `f4c0f604be69087d451fa757508847279172cb3056e5f60d326af9ce3d6d3540`。
FND96/COL96/FGB172の開口なしモデル。旧下面根拠の再生成後も数量を維持し、手動ロック1件の下面は未確定・総量nullを保持した。
円形面判定の最適化前に起動した実行であり、WAL/SLBや開口形状の根拠には数えない。

## 隔離環境と再現

- Docker internal network `cad-refinement-20261006`、PostGIS 17-3.5のtmpfs、host portなし。
- backendイメージ `formwork-cad-backend:latest`、リポジトリを `/repo:ro`、作業先 `/tmp`、upload先もtmpfs。
- 外部AIキー空、外部接続不可。実dev DB、実アカウント、原図面、認証情報は検証へ持ち込まない。
- full suite設定先は空スキーマの `formwork_acceptance_20261006`、fixture先は `formwork_test_acceptance_20261006`。
  `prepare_acceptance_db.py` がDB名と案件0を検査する。実案件baselineは空の設定先を読み、fixtureのdrop/createに巻き込まれない。
- 開口・帳票の並列局所検証は `formwork_test_rules_20261006` / `formwork_test_exports_20261006`。
- 固定364件は専用 `formwork_test_quantity_oracle` に過去の版固定寸法一覧から再構成。10/4の検証器を読取再利用し、結果だけ本フォルダへ保存する。

次のコマンドは、上記の一時ネットワーク/DBとPostGIS拡張を再作成し、`prepare_acceptance_db.py` で空schemaを準備した後の全体実行例。検証終了時に一時DBを削除しているため、そのままの再実行はできない。

```sh
docker run --rm --network cad-refinement-20261006 --read-only \
  --tmpfs /tmp:rw,nosuid,nodev,size=256m \
  --tmpfs /app/uploads:rw,nosuid,nodev,size=64m \
  --entrypoint python -w /tmp \
  -e PYTHONPATH=/repo/backend -e PYTHONDONTWRITEBYTECODE=1 \
  -e AI_PROVIDER=gemini -e GEMINI_API_KEY= -e ANTHROPIC_API_KEY= \
  -e DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/formwork_acceptance_20261006 \
  -v /home/syou/Projects/formwork-cad:/repo:ro \
  formwork-cad-backend:latest \
  -m pytest /repo/backend/tests -q -o asyncio_mode=auto -p no:cacheprovider \
  --tb=short --show-capture=no --disable-warnings --durations=20
```

## 開発環境への反映と復旧点

frontendはDocker build終了0後、`up -d --no-deps frontend` で反映した。
稼働Build IDは `o74fX0MXYGp9DpFStnS2G`、イメージmanifestは
`sha256:1f43f0f45d82176094cac5ddb0ab36b050193119b3bc15685637106cc6886f97`。
`frontend-docker-build.log`、`frontend-deploy.log`、`frontend-root-evidence.json` と `deployed/` が証跡。

**反映直前のfrontendイメージへの復旧タグは確保できていない。**
旧コンテナのconfig digestを指定したtag作成が失敗し、manifestとの対応も確定できなかった。
残っている `before-major-20261002` / `before-robust-20261002` は過去版であり、今回直前への復元保証ではない。
本作業で既存タグを変更・削除していない。別環境での復元受入は引き続き未了とする。
今回検証したfrontendイメージは `verified-refinement-20261006` として別名保存した（`frontend-verified-image.json`）。これは修正後の版であり、修正直前版を復元したという意味ではない。

backend/CeleryはJST 04:09に再起動済み。直前にactive/reserved/scheduled各0・worker応答1を確認し、反映後はAPI HTTP 200 / healthy / DB connected、worker応答1・各キュー0を確認した。
証跡は `runtime-pre-restart.json`、`backend-worker-restart.log`、`runtime-after.json`。両コンテナの新規プロセスで規則版geometry-v5を確認（`runtime-loaded-version.log`）。alembic current/headsは同じ `20260831_staged_import_sessions` で、スキーマの追加変更はない。
実案件の数量再計算・承認解除は行っていない。専用検証DB・internal networkは終了後に削除し、結果ファイルを保持（`cleanup.json`）。元の開発DBや既存worktree/stashは対象にしていない。
ローカル作業ツリーでの修正・開発環境反映であり、今回の変更はcommit/push・本番配備をしていない。

## 次の受入へ渡す条件

1. 基礎梁底面の要否、中心線/内法、開口の箇所数/配置、1㎡比較前の丸めを業務仕様として固定する。
2. 基準案件の図面版・設定・実務者確認済み部材別正解を固定し、取込直後と人の修正後を分けて照合する。
3. 円形開口を含む規模別の計算時間を測定する。単一円形約26秒を許容する前提にはせず、工程別のボトルネックと実務上の待ち時間上限を確認する。
4. 初見実務者3人×2パターンの無助言完走と、実提出帳票・別環境復元を受け入れる。

承認済み実案件を今回の新規則で自動更新することはない。計算候補、担当者の確認、承認版の区別を保つ。
