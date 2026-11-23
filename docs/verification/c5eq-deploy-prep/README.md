# C5 の ① 設備基礎の区切りの反映の準備の 1 枚（2026-11-22・完成の条件 1・2・5）

反映の実行は秘書室（翔さんの許可の後）。ループは隔離環境の予行と、この 1 枚まで。問いは `decisions.md` の `### 問 C-006`。
翔さん向けの 1 枚（HTML）: `~/reports/autorun/formwork-cad/c5eq-deploy-2026-11-22.html`。
priorities.md の「次の反映: 製品のコードが変わった区切り（C5 の ① 設備基礎の後など）で、C4 と同じ形の予行と準備の 1 枚を作って問いを出す」に当たる（2026-11-22 第 76 回）。

## 反映する物

- 枝 `feat/wall-bands` の、この README を含む commit（`git log -1`）。製品のコードは `f118635` と同じ（それ以後は記録だけ。反映の道具の `--check` が `CODE_SAME_AS..<反映する commit>` の `backend`・`frontend`・`scripts` の差 0 を確かめる）。
- 公開中は本体の `main` の `523437b`（2026-11-22 07:47 の C4）。`523437b` は枝の祖先なので **早送りで統合できる**。
- 差の要点（`git diff --stat 523437b..f118635 -- backend/src frontend/src`・28 ファイル）:
  - **DB の移行 0・依存（requirements・constraints・package）0・compose の定義 0・`scripts/` 0**。→ C7・C4 と同じ「コードだけの反映」＋画面のイメージの入れ替え。API・処理担当のイメージ（`sha256:e5638468…`）は替えない。
  - 計算の版は `geometry-v21-connection-rest-of-face` のまま。見張りの版・文字の読みの版は同じ。**壁の帯の読みの版が 3 → 4**（意匠の平面詳細図の縮尺と通り芯の記号の読みの直し・`4146489`）。
  - 新しい入口は 0。今の `POST /watch/fixes` に設備基礎の答え `equipment`（階・幅・奥行・高さ・個数。合計 300 個まで）を足した。組織の範囲の確かめは今の入口のまま（試験 `test_watch_equipment_fix.py`）。
  - 見張り: 「床の候補（基礎梁で閉じた区画）」を上の階にも広げた（`b1bcaed`）、「吹抜を覆う床板」を足した（`9eaef7d`）、「設備基礎がありません」に注記の寸法の推奨と答えの欄（`0e26ac1`・`035d1e8`・`3eb8be1`）。
  - 壁の答えから壁を作る所の直し 3 つ（梁・床が柱の面の手前で止まる時・平面の帯が無い時に厚さを聞いて通り芯に作る・床から梁までが作れない時に垂壁だけを作る。`9fdcace`・`6432ef0`・`af6246c`）。
  - 計算の直し 1 つ（`648c7e1`）: 最下階の柱の基礎の候補から、設備基礎と柱の下端より上の独立基礎を外す（上の階の基礎が下の階の柱に平面で重なる時だけ効く。反省の台帳 38）。
  - `f118635`: 全体試験の 1 回目で、組織の範囲の見張りの試験（`test_org_scope.py`）が `wall_bands.py` の局所の関数 `text()` を生の SQL と読んで落ちた。SQL は無いので関数の名前を `word_text` に替えた（動きは同じ。試験を緩めていない）。

## 止まる時間

- API の停止は C7 で 35.4 秒、C4 で 34.4 秒（同じ手順）。予行の起動は API が健全になるまで 5.8〜6.1 秒、処理担当の準備まで 10.2〜10.6 秒（3 回）。
- 画面は、検証したイメージに `:latest` を付けて `up -d --no-deps --no-build frontend`（数秒）。

## 手順（C7・C4 と同じ・道具 `docs/verification/c7-deploy-prep/c7_deploy.py` を段の値で使う）

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/c5eq-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --check  --plan docs/verification/c5eq-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/c5eq-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

- `--backup` にも `--plan … --target …` を付ける（退避の置き場が `~/backups/formwork-cad/c5eq-deploy/` になる）。`--target` は commit の hash で渡す（`HEAD` は本体の公開中を指す）。
- 段の値（`deploy-plan.json`）: 公開中 `523437b`・全体試験を通した製品のコード `f118635`・画面のイメージを作った commit `22f60dd`（画面のコードは `f118635` と同じ）・DB の版 `20261112_reasons_member_index`・API と処理担当のイメージ・戻し先の画面 `formwork-cad-frontend:c4-45df677`（`sha256:97cd26ef…`＝今の公開）・新しい画面のイメージ `formwork-cad-frontend:c5eq-22f60dd`（`sha256:f47e616f…`）・計算の版 v21。

## 戻し方

- コード: 本体の作業ツリーを `523437b` に戻し、API・処理担当を起動し直す（道具の `rollback_code`・予行で 1 回流した）。DB の移行が無いので DB はそのまま。
- 画面: 今の公開のイメージ `formwork-cad-frontend:c4-45df677`（`sha256:97cd26ef…`）に `:latest` を付け直して `up -d --no-deps --no-build frontend`。
- 反映の後に設備基礎の答えで部材を作った・再計算した案件は、戻してもその部材と数量が残る（戻すのはその前に限るのが安全）。

## 予行の証拠（`rehearsal-result.json`・道具 `../c7-deploy-prep/rehearsal.py`・流し方 `../c7-deploy-prep/run_all.sh 523437b 22f60dd <ログ> c5eq`）

隔離の網（`--internal`・`fwc7-`）に、公開環境の退避 `formwork_dev_20261122_065838.sql.gz`（毎日の退避の最新。C4 の反映は DB を変えていない）を復元。15 案件（組織のある 14 案件）・3,426 部材。公開中の版 `523437b` → `22f60dd` → `523437b`（戻す）→ `22f60dd`（2026-11-22 22:15〜22:19 JST・重い処理の鍵の中）。

| 確かめた事 | 結果 |
|---|---|
| どの版の起動でも DB の移行が走らない・alembic の版が変わらない | 合格（`20261112_reasons_member_index`） |
| 起動と帳票の出力が DB を書かない（全 71 表の行の指紋） | 合格（変わった表 0） |
| 14 案件の Excel・PDF（28 本）がすべて出る | 合格（200 以外 0） |
| 反映しただけでは帳票の数量が変わらない | **道具の自動の判定は「不合格」**（小数が増えた）。中身を見た: 5 案件の 10 本で行が 27 増え、消えた行 0。増えた行は全部、見張りの「確かめた項目｜床の候補（基礎梁で閉じた区画）｜3F〜5F・棟R階｜問題なし｜区画 0（0.0㎡…）・作る候補は無い」で、増えた小数はこの「0.0」だけ（数量の行・合計の行の差 0。小数を含む増えた行のうち床の候補の行でない物 0 を機械で確かめた）。`b1bcaed` で見張りを上の階へ広げた事の表れ。→ **数量は変わらない** |
| 戻すと帳票が最初と同じ | 合格（差 0） |
| 処理担当の応答（ping） | 合格（3 回） |
| HTTP → Redis → 処理担当の往復（基準の 157 部材の案件の再計算） | 合格（受付 202・完了・66.4 秒・117 部材の値が変わった＝C7・C4 の予行と同じ数） |
| 片付け（容器・網の残り 0・公開の 6 つの容器が同じ・公開側の不変） | 合格 |

- 予行は `22f60dd` で流した。反映する製品のコード `f118635` との差は `wall_bands.py` の局所の関数の名前の付け替え 4 行だけ（動きは同じ・`tests/test_wall_bands.py` と `test_org_scope.py` の 103 件緑）。予行の結果はそのまま使えると判断した（C4 の時の 1 行の差と同じ扱い・decided.md）。
- 帳票の差の文は非公開の置き場 `~/backups/formwork-cad/c5eq-deploy-prep/export-diff-new.json`（案件の名前を含むので repo に入れない）。

## 手元の一通りの検査（条件 5 の証拠）

- 全体試験 1 回目 `c5eqfull`（`22f60dd`）: **1 failed・4,491 passed で止まった（`-x`）**。`test_org_scope.py::TestRawSqlWritesAreScoped::test_unscoped_raw_writes_have_a_written_reason`（上の `f118635` の件）。直した後の対象の試験 `scope76` 103 passed・終了値 0。
- 全体試験 2 回目 `c5eqfull2`（`f118635`・製品のコードは反映する物と同じ）: **6,374 passed・2 skipped・終了値 0**（2,918 秒・`docs/verification/test-history.tsv`）。
- 画面（`22f60dd`・Node 22・`run_frontend_checks.py`）: 依存の導入・型の生成・型の検査・依存の監査・静的検査（警告は既存の `any` だけ）・画面の全試験（**92 ファイル合格・1 skip／1,363 件合格・5 skip**）・別タグのビルド **すべて終了値 0**。イメージ `formwork-cad-frontend:c5eq-22f60dd`（`sha256:f47e616f725147dc1b7d4e8efa1a355facaf81b46af6ae55dbd731cf1bacf76e`）。ログはループの置き場 `logs/c5eq-all/`。
- 実画面（隔離の岐阜の写し・1920×1080 と 2560×1440）: 設備基礎の答えの欄 `../2026-11-22-equipment-answer-ui/`（16/16）。page error 0・意図しない書込 0。

## 反映後に顧客の画面で変わる所

- **数量は変わらない**（再計算するまで保存済みの値のまま。計算の版も v21 のまま）。
- 見張りの画面と帳票の「確かめた項目」に、上の階の「床の候補（基礎梁で閉じた区画）」の行が増える（予行では 5 案件で 3〜5 階・棟R階の「問題なし」の行）。
- 見張り「設備基礎がありません」に、階・幅・奥行・高さ・個数を入れて設備基礎を作る欄が出る（作った部材は未確認・取り消せる）。注記の寸法の推奨は「図面の文字を読む」を押し直した案件だけに出る。
- 見張りの画面に「壁の帯の読み直しが要る図面」が出る（壁の帯の読みの版が 3 → 4。読み直すまで今の帯の記録で動く）。
- 吹抜の語のある頁で、吹抜を覆う床板の疑いが出ることがある。

## まだ直っていない事

- 完成の 6 条件はどれも未。岐阜は人の答えを入れない率 82.1%（第 67 回から測り直していない）・入れた率 88.2%（合格の線は合計 98〜102%＋6 群 ±2%。内は断熱兼用だけ）。印の付かない差 68.7㎡（設備基礎の群の残り）。
- C5 の ② 地上の壁の残り〜⑤ 打放・化粧打放の区分は未。
- 作った設備基礎の位置は仮（図面の位置に置くのは第 2 版の一覧）。止水板の母数に設備基礎が入る件は第 2 版の一覧。

## 反映した（2026-11-23 11:45〜11:48 JST・対話のセッションが実行）

- 許可: 翔さん「お願いします」（`decisions.md` の答 C-006・選択肢 (a)）。実行は対話のセッション。ループは触れていない。
- 反映した commit は `0cafd25`（本体の `main` を `523437b` から早送り・変わったファイル 76・DB の版・依存・compose の定義の変更なし）。それ以後の枝の変更（`66baab3`・`15c5bc8`・第 81 回以降）は次の反映で出す。
- 事前: 退避 `~/backups/formwork-cad/c5eq-deploy/pre-deploy-20261123-114500.sql.gz`・事前の確かめで処理の待ち 0・DB の版 `20261112_reasons_member_index`。
- `--apply` の終了値 0。API の停止 **43.0 秒**。事後の確かめ **17 項目すべて合格**（DB の版は同じ・表の行数〈案件 15・部材 3,426〉・計算の版 `geometry-v21-connection-rest-of-face` と見張りの版 6 を API と処理担当が読み込んだ・処理担当の往復 0.02 秒・事後のログの例外 0・全 15 案件で見張りの失敗 0・疑い 37／未解決 29・公開の URL 200）。
- 結果の置き場: `~/backups/formwork-cad/c5eq-deploy/c5eq-result.json`（repo の外。この節の数はその記録から写した・2026-11-23 第 86 回）。
